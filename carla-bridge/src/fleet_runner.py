"""Run three CARLA vehicles with front LiDAR and write V2 observations.

Thin CARLA layer over the tested modules (front_lidar, carla_observation,
run_manifest, vehicle_stream). Requires a running CARLA server; the client
runs in the carla-bridge container (see run-fleet.sh).

Outputs in OUT_DIR:
  manifest.json          session identity, actor/sensor IDs, clock origins, settings
  vehicle-00N.jsonl      one V2-C2 observation per line (observation_publisher input)
  run-log.jsonl          per-frame reason codes and measured distances
  summary.json           counts, pacing lag and cleanup result

  ground-truth.jsonl     one line per applied scenario change (independent of observations)

Every line is flushed as written, so a publisher can follow a live run.
CONTROL=1 serves the per-vehicle scenario provider (ports CONTROL_PORT_BASE+N);
SCENARIO=<file> applies a timeline; DURATION_SECONDS=0 runs until SIGINT/SIGTERM.
Session generation is claimed from SESSION_STATE before anything is written.

Environment: CARLA_HOST (host.docker.internal), CARLA_PORT (2000),
DURATION_SECONDS (30), OUT_DIR (/out), SPAWN_POINTS ("1,2,3"),
EXPECT_MAP (Town10HD_Opt), DRIVE (0 = parked, 1 = autopilot), SEED (7),
SESSION_STATE (/state/session-state.json),
BROKER_ENDPOINTS (host:port x3 for vehicle-001..003; default kuksa-00N:55555),
SESSION_ID + SESSION_GENERATION (an externally approved session; default: generated
ID and the next persisted generation).
"""

import json
import os
import queue
import random
import signal
import time
from datetime import datetime, timezone
from pathlib import Path

import carla

from carla_observation import to_json_line
from scenario_provider import serve
from ground_truth import expected_distance, ground_truth_line
from line_sink import LineSink
from run_manifest import VEHICLE_IDS, build_manifest, parse_broker_endpoints, session_of
from scenario_control import ScenarioControl
from scenario_timeline import due, load_timeline, one_per_vehicle
from session_state import claim_session, claim_vehicle_sessions, ensure_fresh_state, world_lock
from sessions_file import load_sessions
from spectator import chase_pose, parse_spectator
from vehicle_stream import VehicleStream, pace_delay

FIXED_DELTA_SECONDS = 0.1
SENSOR_Z_METERS = 1.5
LIDAR_ATTRIBUTES = {
    "channels": "32",
    "range": "50",
    "points_per_second": "100000",
    "rotation_frequency": "10",
    "upper_fov": "10",
    "lower_fov": "-30",
    "sensor_tick": "0.0",
}
SENSOR_TIMEOUT_SECONDS = 2.0
PROP_BLUEPRINT = "static.prop.trafficwarning"  # 2.9 m wide: the LiDAR sees it from 35 m
# Obstruction follows V1's ladder (vehicle-simulator/src/lidar_trajectory.py): the
# obstacle's near face steps 30 -> 20 -> 8 -> 3 m ahead of the LiDAR (V1's first rung
# is 35 m; CARLA's LiDAR does not reliably detect the obstacle there), one rung per V1
# publish interval, holds at 3 m, and steps back out on clear before removal.
LADDER_METERS = (30.0, 20.0, 8.0, 3.0)
RUNG_SECONDS = 5.0
PROP_NEAR_FACE_OFFSET = 1.19      # prop origin minus near face (trafficwarning, Town10);
                                  # corrected from the spawned prop's bounding box
DEGRADED_RANGE_METERS = "1.0"     # temporary sensor whose scans are empty (INVALID_FRAME)
WARMUP_TICKS = 10


def env(name, default):
    return os.environ.get(name, default)


def spawn_vehicle(world, blueprints, spawn_point, vehicle_id):
    blueprint = blueprints.find("vehicle.tesla.model3")
    blueprint.set_attribute("role_name", vehicle_id)
    actor = world.try_spawn_actor(blueprint, spawn_point)
    if actor is None:
        raise RuntimeError(f"spawn point blocked for {vehicle_id}")
    return actor


def attach_lidar(world, blueprints, vehicle):
    blueprint = blueprints.find("sensor.lidar.ray_cast")
    for key, value in LIDAR_ATTRIBUTES.items():
        blueprint.set_attribute(key, value)
    box = vehicle.bounding_box
    mount = carla.Transform(carla.Location(x=box.location.x + box.extent.x, z=SENSOR_Z_METERS))
    sensor = world.spawn_actor(blueprint, mount, attach_to=vehicle)
    frames = queue.Queue()
    sensor.listen(frames.put)
    return sensor, frames, {"x": round(mount.location.x, 3), "y": 0.0, "z": SENSOR_Z_METERS,
                            "pitch": 0.0, "yaw": 0.0, "roll": 0.0}


def frame_for(frames, wanted):
    """Return the sensor data for world frame `wanted`, discarding older data."""
    deadline = time.monotonic() + SENSOR_TIMEOUT_SECONDS
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        try:
            data = frames.get(timeout=remaining)
        except queue.Empty:
            return None
        if data.frame >= wanted:
            return data


def existing_fleet_actors(actors):
    """(id, role) of vehicles already carrying one of our vehicle IDs as role_name."""
    return [(a.id, a.attributes.get("role_name")) for a in actors
            if a.type_id.startswith("vehicle.") and a.attributes.get("role_name") in VEHICLE_IDS]


def approved_session():
    """SESSION_ID and SESSION_GENERATION together, or neither."""
    session_id, generation = env("SESSION_ID", ""), env("SESSION_GENERATION", "")
    if bool(session_id) != bool(generation):
        raise SystemExit("set SESSION_ID and SESSION_GENERATION together")
    if not session_id:
        return None, None
    if not generation.isdigit() or int(generation) < 1 or session_id != session_id.strip():
        raise SystemExit("SESSION_GENERATION must be an integer >= 1 and SESSION_ID unpadded")
    return session_id, int(generation)


class ScenarioWorld:
    """Per-vehicle scenario effects in the CARLA world, applied between ticks.

    Effects are independent per vehicle and per kind: an obstruction prop, a
    dropout flag (frames discarded) and a degradation sensor (short range, empty
    scans). Each apply returns (ok, ground-truth line).
    """

    def __init__(self, world, blueprints, manifest, vehicles, mounts):
        self.world, self.blueprints, self.manifest = world, blueprints, manifest
        self.vehicles = {vid: (actor, sensor) for vid, actor, sensor, _ in vehicles}
        self.mounts = mounts
        self.props, self.dropout, self.degraded = {}, set(), {}
        self.ladders = {}  # vid -> {"rung": index, "inward": bool, "next": simulation seconds}
        self.near_face = PROP_NEAR_FACE_OFFSET

    def active(self, vid):
        """Whether an obstruction is in effect (heading in or holding), not clearing."""
        return vid in self.ladders and self.ladders[vid]["inward"]

    def _place(self, vid, rung):
        """Put the barrier's near face LADDER_METERS[rung] ahead of the sensor."""
        actor, _ = self.vehicles[vid]
        sensor_x = self.mounts[vid]["x"]
        old = self.props.pop(vid, None)
        if old is not None and not old.destroy():
            self.props[vid] = old
            raise RuntimeError("could not remove the previous barrier")
        target = LADDER_METERS[rung]
        for _ in range(2):  # second spawn only if the measured near face is off by > 1 cm
            x = sensor_x + target + self.near_face
            prop = self.world.spawn_actor(
                self.blueprints.find(PROP_BLUEPRINT),
                carla.Transform(carla.Location(x=x, z=SENSOR_Z_METERS - 1.0)), attach_to=actor)
            box = prop.bounding_box
            measured = box.extent.x - box.location.x
            if abs(measured - self.near_face) <= 0.01:
                break
            self.near_face = measured
            prop.destroy()
        self.props[vid] = prop
        return prop, {"distanceMeters": expected_distance(sensor_x, x + box.location.x, box.extent.x),
                      "sensorAvailable": True, "rung": rung}

    def advance(self, frame, simulation_seconds):
        """Move every due ladder one rung; returns [(ok, ground-truth line)]."""
        results, wall = [], datetime.now(timezone.utc)
        for vid in sorted(self.ladders):
            ladder = self.ladders[vid]
            if simulation_seconds < ladder["next"]:
                continue
            ladder["next"] += RUNG_SECONDS
            def line(event, expected, prop=None):
                return self._line(vid, "LIDAR_OBSTRUCTION", event, "LADDER", (None, None), frame,
                                  simulation_seconds, wall, expected, prop=prop)
            try:
                if ladder["inward"]:
                    if ladder["rung"] == len(LADDER_METERS) - 1:
                        continue                                  # holding at the last rung
                    ladder["rung"] += 1
                elif ladder["rung"] == 0:
                    prop = self.props.pop(vid)
                    if not prop.destroy():
                        self.props[vid] = prop
                        results.append((False, line("CLEAR_FAILED", {}, prop)))
                        continue
                    del self.ladders[vid]
                    results.append((True, line("CLEARED", {"obstructionRemoved": True}, prop)))
                    continue
                else:
                    ladder["rung"] -= 1
                prop, expected = self._place(vid, ladder["rung"])
                results.append((True, line("RUNG", expected, prop)))
            except RuntimeError as error:
                results.append((False, line("FAILED", {"error": str(error)})))
        return results

    def owned(self):
        return list(self.props.values()) + [sensor for sensor, _ in self.degraded.values()]

    def frames_for(self, vid, frames):
        return self.degraded[vid][1] if vid in self.degraded else frames

    def _line(self, vid, scenario, event, trigger, ids, frame, simulation_seconds, wall, expected,
              prop=None):
        actor, sensor = self.vehicles[vid]
        active_sensor = self.degraded[vid][0] if vid in self.degraded else sensor
        return ground_truth_line(
            manifest=self.manifest, vehicle_id=vid, actor_id=actor.id, sensor_id=active_sensor.id,
            prop_actor_id=prop.id if prop is not None else None, scenario=scenario, event=event,
            trigger=trigger, action_id=ids[0], trace_id=ids[1], frame=frame,
            simulation_seconds=simulation_seconds, wall_utc=wall, expected=expected)

    def apply(self, vid, action, trigger, ids, frame, simulation_seconds):
        wall = datetime.now(timezone.utc)
        actor, sensor = self.vehicles[vid]
        sensor_x = self.mounts[vid]["x"]
        def line(scenario, event, expected, prop=None):
            return self._line(vid, scenario, event, trigger, ids, frame, simulation_seconds, wall,
                              expected, prop=prop)
        try:
            if action in ("INJECT_SCENARIO", "INJECT_OBSTRUCTION"):
                ladder = self.ladders.get(vid)
                if ladder is not None and ladder["inward"]:
                    return True, line("LIDAR_OBSTRUCTION", "NOOP", {"active": True})
                if ladder is not None:                            # clearing: turn back in
                    ladder.update(inward=True, next=simulation_seconds + RUNG_SECONDS)
                    rung = ladder["rung"]
                    return True, line("LIDAR_OBSTRUCTION", "INJECTED",
                                      {"distanceMeters": LADDER_METERS[rung],
                                       "sensorAvailable": True, "rung": rung},
                                      prop=self.props.get(vid))
                prop, expected = self._place(vid, 0)
                self.ladders[vid] = {"rung": 0, "inward": True,
                                     "next": simulation_seconds + RUNG_SECONDS}
                return True, line("LIDAR_OBSTRUCTION", "INJECTED", expected, prop=prop)
            if action in ("CLEAR_SCENARIO", "CLEAR_OBSTRUCTION"):
                ladder = self.ladders.get(vid)
                if ladder is None or not ladder["inward"]:
                    return True, line("LIDAR_OBSTRUCTION", "NOOP", {"active": False})
                ladder.update(inward=False, next=simulation_seconds + RUNG_SECONDS)
                return True, line("LIDAR_OBSTRUCTION", "CLEAR_REQUESTED",
                                  {"obstructionRemoving": True, "rung": ladder["rung"]},
                                  prop=self.props.get(vid))
            if action == "DROPOUT_START":
                self.dropout.add(vid)
                return True, line("DROPOUT", "DROPOUT_STARTED", {"observations": "none"})
            if action == "DROPOUT_END":
                self.dropout.discard(vid)
                return True, line("DROPOUT", "DROPOUT_ENDED", {"observations": "resume"})
            if action == "DEGRADE_START":
                if vid in self.degraded:
                    return True, line("DEGRADATION", "NOOP", {"sensorAvailable": False})
                blueprint = self.blueprints.find("sensor.lidar.ray_cast")
                for key, value in {**LIDAR_ATTRIBUTES, "range": DEGRADED_RANGE_METERS}.items():
                    blueprint.set_attribute(key, value)
                temporary = self.world.spawn_actor(
                    blueprint, carla.Transform(carla.Location(x=sensor_x, z=SENSOR_Z_METERS)),
                    attach_to=actor)
                frames = queue.Queue()
                temporary.listen(frames.put)
                self.degraded[vid] = (temporary, frames)
                return True, line("DEGRADATION", "DEGRADE_STARTED",
                                  {"sensorAvailable": False, "distanceMeters": None})
            if action == "DEGRADE_END":
                entry = self.degraded.get(vid)
                if entry is None:
                    return True, line("DEGRADATION", "NOOP", {"sensorAvailable": True})
                ground = line("DEGRADATION", "DEGRADE_ENDED", {"sensorAvailable": True})
                del self.degraded[vid]
                entry[0].stop()
                entry[0].destroy()
                return True, ground
        except RuntimeError as error:
            return False, line(action, "FAILED", {"error": str(error)})
        raise ValueError(f"unknown action {action}")


def apply_and_tick(world, scenario_world, controls, steps, truth, next_frame, next_seconds):
    """Apply this tick's changes, tick, then confirm them.

    Timeline steps go first; a vehicle a step touched takes no HTTP change this
    tick. Only once world.tick() has completed and produced `next_frame`, the
    frame the changes were applied for, are their effects written to the ground
    truth and the HTTP actions reported SUCCEEDED. If the tick raises or lands on
    another frame, nothing is recorded as confirmed and each action is FAILED;
    a raised error propagates. Returns the frame the tick produced.
    """
    touched = {step.vehicle_id for step in steps}
    applied = []  # (vehicle, control or None, change or None, ok, ground line)
    for ok, ground in scenario_world.advance(next_frame, next_seconds):
        applied.append((json.loads(ground)["vehicleId"], None, None, ok, ground))
    for step in steps:
        ok, ground = scenario_world.apply(step.vehicle_id, step.action, "TIMELINE",
                                          (None, None), next_frame, next_seconds)
        applied.append((step.vehicle_id, None, None, ok, ground))
    for vid, control in controls.items():
        if vid in touched:
            continue
        for change in control.drain():
            ok, ground = scenario_world.apply(vid, change.action, "ACTION",
                                              (change.action_id, change.trace_id),
                                              next_frame, next_seconds)
            applied.append((vid, control, change, ok, ground))
    try:
        wanted = world.tick()
    except BaseException:
        for vid, control, change, _, ground in applied:
            if control is not None:
                control.complete(change, False, json.loads(ground),
                                 world_active=scenario_world.active(vid))
        raise
    verified = wanted == next_frame
    for vid, control, change, ok, ground in applied:
        if ok and verified:
            truth.write(ground)
        if control is not None:
            control.complete(change, ok and verified, json.loads(ground),
                             world_active=scenario_world.active(vid))
    return wanted


def follow(world, actor):
    """Move CARLA's window camera behind `actor` (this runner's own client)."""
    t = actor.get_transform()
    x, y, z, pitch, yaw = chase_pose(t.location.x, t.location.y, t.location.z, t.rotation.yaw)
    world.get_spectator().set_transform(
        carla.Transform(carla.Location(x=x, y=y, z=z), carla.Rotation(pitch=pitch, yaw=yaw)))


def session_summary(manifest):
    """Per-vehicle sessions, plus the legacy top-level sessionId/sessionGeneration
    when the run used one shared session (as earlier summaries did)."""
    result = {"sessions": {vid: dict(zip(("sessionId", "sessionGeneration"),
                                         session_of(manifest, vid))) for vid in VEHICLE_IDS}}
    if "sessionId" in manifest:
        result.update(sessionId=manifest["sessionId"],
                      sessionGeneration=manifest["sessionGeneration"])
    return result


def _stop_on_sigterm(signum, frame):
    raise KeyboardInterrupt


def main(connect=lambda host, port: carla.Client(host, port)):
    # docker stop sends SIGTERM: stop the loop and run cleanup.
    signal.signal(signal.SIGTERM, _stop_on_sigterm)
    out = Path(env("OUT_DIR", "/out"))
    out.mkdir(parents=True, exist_ok=True)
    duration = float(env("DURATION_SECONDS", "30"))
    spawn_indices = [int(i) for i in env("SPAWN_POINTS", "1,2,3").split(",")]
    expect_map = env("EXPECT_MAP", "Town10HD_Opt")
    drive = env("DRIVE", "0") == "1"
    seed = int(env("SEED", "7"))
    random.seed(seed)
    # Everything a run is configured with is validated before CARLA is touched or a
    # session is claimed. Unset BROKER_ENDPOINTS keeps the Compose names kuksa-00N:55555.
    brokers = parse_broker_endpoints(env("BROKER_ENDPOINTS", "")) if env("BROKER_ENDPOINTS", "") else None
    timeline = load_timeline(env("SCENARIO", "")) if env("SCENARIO", "") else []
    control_base = int(env("CONTROL_PORT_BASE", "8190")) if env("CONTROL", "0") == "1" else None
    spectator = parse_spectator(env("SPECTATOR", ""))
    approved_id, approved_generation = approved_session()
    # Distinct authorized sessions per vehicle (#73 sessions.json), or one session.
    sessions = load_sessions(env("SESSIONS_FILE", "")) if env("SESSIONS_FILE", "") else None
    if sessions is not None and approved_id is not None:
        raise SystemExit("set SESSIONS_FILE or SESSION_ID/SESSION_GENERATION, not both")
    state_path = env("SESSION_STATE", "/state/session-state.json")
    if sessions is not None:
        ensure_fresh_state(os.path.dirname(state_path) or ".")  # before any world change

    client = connect(env("CARLA_HOST", "host.docker.internal"), int(env("CARLA_PORT", "2000")))
    client.set_timeout(30.0)
    world = client.get_world()
    # One runner per CARLA world, keyed on the episode the server reports (any host
    # alias reaches the same key), held for the whole run, before anything changes.
    # Ownership lives in OWNER_DIR, fixed for the host, never in the selected
    # RUNNER_STATE, so runners with different state directories still exclude
    # each other.
    owner_dir = env("OWNER_DIR", "/owners")
    os.makedirs(owner_dir, exist_ok=True)
    ownership = world_lock(owner_dir, world.id)
    try:
        if sessions is not None:
            # Recheck now that this runner owns the world, before CARLA changes.
            ensure_fresh_state(os.path.dirname(state_path) or ".")
        run(client, world, out, duration, spawn_indices, expect_map, drive, seed, brokers,
            timeline, control_base, state_path, approved_id, approved_generation, sessions,
            spectator)
    finally:
        ownership.release()


def run(client, world, out, duration, spawn_indices, expect_map, drive, seed, brokers,
        timeline, control_base, state_path, approved_id, approved_generation, sessions=None,
        spectator=None):
    map_name = world.get_map().name
    if not map_name.endswith(expect_map):
        raise SystemExit(f"loaded map {map_name} is not {expect_map}; load it in CARLA first")
    foreign = existing_fleet_actors(world.get_actors())
    if foreign:
        raise SystemExit(f"CARLA world already has fleet vehicles {foreign}; stop that runner first")

    original = world.get_settings()
    owned, sensors, summary = [], [], {"cleanup": None}
    servers, scenario_owned, mount_by_vehicle = [], [], {}
    traffic = None
    try:
        settings = world.get_settings()
        settings.synchronous_mode = True
        settings.fixed_delta_seconds = FIXED_DELTA_SECONDS
        world.apply_settings(settings)
        if drive:
            traffic = client.get_trafficmanager()
            traffic.set_synchronous_mode(True)
            traffic.set_random_device_seed(seed)

        blueprints = world.get_blueprint_library()
        spawn_points = world.get_map().get_spawn_points()
        vehicles = []
        for vehicle_id, index in zip(VEHICLE_IDS, spawn_indices):
            actor = spawn_vehicle(world, blueprints, spawn_points[index], vehicle_id)
            owned.append(actor)
            sensor, frames, mount = attach_lidar(world, blueprints, actor)
            sensors.append(sensor)
            mount_by_vehicle[vehicle_id] = mount
            vehicles.append((vehicle_id, actor, sensor, frames))
            if drive:
                actor.set_autopilot(True, traffic.get_port())

        for _ in range(WARMUP_TICKS):
            world.tick()
        # Bracket the anchor: the simulation origin and the UTC reading are taken
        # within this window, which is recorded as the anchor uncertainty.
        before = time.monotonic()
        simulation_origin = world.get_snapshot().timestamp.elapsed_seconds
        utc_origin = datetime.now(timezone.utc)
        wall_origin = time.monotonic()
        uncertainty = round(wall_origin - before, 6)
        if sessions is not None:
            claim_vehicle_sessions(os.path.dirname(state_path) or ".", sessions, utc_origin)
            session_fields = {"sessions": sessions}
        else:
            session_id = approved_id or f"carla-{utc_origin:%Y%m%dT%H%M%S%fZ}"
            generation = claim_session(state_path, session_id=session_id, utc_origin=utc_origin,
                                       generation=approved_generation)
            session_fields = {"session_id": session_id, "generation": generation}

        manifest = build_manifest(
            **session_fields,
            utc_origin=utc_origin, simulation_origin=simulation_origin,
            clock_uncertainty_seconds=uncertainty,
            brokers=brokers,
            actors=[(vid, actor.id, sensor.id) for vid, actor, sensor, _ in vehicles],
            run={
                "map": map_name,
                "carlaServerVersion": client.get_server_version(),
                "carlaClientVersion": client.get_client_version(),
                "fixedDeltaSeconds": FIXED_DELTA_SECONDS,
                "synchronousMode": True,
                "drive": drive,
                "seed": seed,
                "spawnPointIndices": spawn_indices,
                "sensor": {"type": "sensor.lidar.ray_cast", "attributes": LIDAR_ATTRIBUTES,
                           "transformRelativeToActor": mount},
                "region": {"x": [0, 50], "absY": 1.5, "z": [-1.0, 1.0]},
            })
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

        mounts = {vid: m for vid, m in mount_by_vehicle.items()}
        scenario_world = ScenarioWorld(world, blueprints, manifest, vehicles, mounts)
        controls = {}
        if control_base is not None:
            for number, vid in enumerate(VEHICLE_IDS, start=1):
                controls[vid] = ScenarioControl(vid)
                servers.append(serve(controls[vid], control_base + number))
        streams = {vid: VehicleStream(manifest, vid) for vid, _, _, _ in vehicles}
        files = {vid: LineSink(out / f"{vid}.jsonl") for vid, _, _, _ in vehicles}
        log = LineSink(out / "run-log.jsonl")
        truth = LineSink(out / "ground-truth.jsonl")
        counts = {vid: {"observations": 0, "missing": 0, "stale": 0, "dropped": 0} for vid in streams}
        max_lag = 0.0
        try:
            elapsed_simulation = 0.0
            while True:
                # Wait until the wall clock reaches the next frame's simulation time,
                # so each source timestamp is at or before its processing time.
                next_simulation = elapsed_simulation + FIXED_DELTA_SECONDS
                time.sleep(pace_delay(next_simulation, time.monotonic() - wall_origin))
                # Apply scenario changes before the tick; they take effect in the next
                # frame, which is the frame recorded in ground truth.
                next_frame = world.get_snapshot().frame + 1
                next_seconds = simulation_origin + next_simulation
                # At most one change per vehicle per tick: the rest wait a tick.
                now, later = one_per_vehicle(due(timeline, next_simulation))
                timeline[:0] = later
                wanted = apply_and_tick(world, scenario_world, controls, now, truth,
                                        next_frame, next_seconds)
                if spectator is not None:
                    follow(world, next(a for v, a, _, _ in vehicles if v == spectator))
                elapsed_simulation = world.get_snapshot().timestamp.elapsed_seconds - simulation_origin
                if duration > 0 and elapsed_simulation > duration:
                    break
                for vid, actor, _, frames in vehicles:
                    data = frame_for(frames, wanted)
                    if vid in scenario_world.degraded:
                        data = frame_for(scenario_world.frames_for(vid, frames), wanted)
                    if vid in scenario_world.dropout:
                        log.write(json.dumps(streams[vid].on_missing(
                            wanted, round(elapsed_simulation + simulation_origin, 3))) + "\n")
                        counts[vid]["dropped"] += 1
                        continue
                    if data is None:
                        entry = streams[vid].on_missing(wanted, round(elapsed_simulation + simulation_origin, 3))
                        counts[vid]["missing"] += 1
                    else:
                        v = actor.get_velocity()
                        observation, entry = streams[vid].on_frame(
                            data.frame, data.timestamp, bytes(data.raw_data),
                            {"x": v.x, "y": v.y, "z": v.z}, datetime.now(timezone.utc))
                        if observation is None:
                            counts[vid]["stale"] += 1
                        else:
                            files[vid].write(to_json_line(observation))
                            counts[vid]["observations"] += 1
                    log.write(json.dumps(entry) + "\n")
                max_lag = max(max_lag, time.monotonic() - wall_origin - elapsed_simulation)
        except KeyboardInterrupt:
            pass
        finally:
            for control in controls.values():
                control.stop()
            for server in servers:
                server.shutdown()
            scenario_owned.extend(scenario_world.owned())
            for handle in list(files.values()) + [log, truth]:
                handle.close()
        summary.update({**session_summary(manifest),
                        "counts": counts,
                        "maxWallLagSeconds": round(max_lag, 3)})
    finally:
        # Each step runs even if the one before it fails: settings are always
        # restored, and the caller always releases ownership.
        everything = scenario_owned + sensors + owned
        try:
            for sensor in sensors + [a for a in scenario_owned if a.type_id.startswith("sensor.")]:
                sensor.stop()
            destroyed = client.apply_batch_sync(
                [carla.command.DestroyActor(a.id) for a in everything], True)
            summary["cleanup"] = {"owned": len(everything), "scenarioActors": len(scenario_owned),
                                  "errors": [r.error for r in destroyed if r.error]}
        except Exception as error:
            summary["cleanup"] = {"owned": len(everything), "scenarioActors": len(scenario_owned),
                                  "errors": [repr(error)]}
            raise
        finally:
            try:
                if traffic is not None:
                    traffic.set_synchronous_mode(False)
            finally:
                world.apply_settings(original)
                (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
                print(json.dumps(summary))

if __name__ == "__main__":
    main()
