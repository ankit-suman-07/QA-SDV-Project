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
DURATION_SECONDS (30), OUT_DIR (/out), SPAWN_POINTS ("1,88,105"),
EXPECT_MAP (Town10HD_Opt), DRIVE (0 = parked, 1 = autopilot), SEED (7),
SESSION_STATE (/state/session-state.json),
BROKER_ENDPOINTS (host:port x3 for vehicle-001..003; default kuksa-00N:55555),
SESSION_ID + SESSION_GENERATION (an externally approved session; default: generated
ID and the next persisted generation).
"""

import json
import math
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
from ground_truth import ground_truth_line
from line_sink import LineSink
from run_manifest import VEHICLE_IDS, build_manifest, parse_broker_endpoints, session_of
from scenario_control import ScenarioControl
from scenario_timeline import due, load_timeline, one_per_vehicle
from session_state import (claim_session, claim_vehicle_sessions, ensure_fresh_state,
                           ensure_not_per_vehicle, world_lock)
from sessions_file import load_sessions
from approach import (APPROACH_METERS, CRUISE_KMH, MIN_APPROACH_METERS, gap_to_face,
                      speed_command, straight_ahead)
from spectator import camera_target, chase_pose, parse_spectator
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
PROP_BLUEPRINT = "static.prop.trafficwarning"  # 2.9 m wide: detected from 30 m
# Obstruction: a fixed obstacle placed in the target car's lane APPROACH_METERS ahead;
# the car drives toward it and slows/stops from its own LiDAR reading (approach.py).
DEGRADED_RANGE_METERS = "1.0"     # temporary sensor whose scans are empty (INVALID_FRAME)
WARMUP_TICKS = 50  # 5 s of simulation before the UTC anchor: autopilot/Traffic Manager
                   # start-up is slow, and ticks before the anchor do not delay source time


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


def frame_for(frames, wanted, deadline):
    """Return the sensor data measured on world frame `wanted`, or None.

    Older data is discarded. Data from a later frame is not this tick's reading: it
    is put back at the front of the queue for its own tick and None is returned.
    `deadline` (time.monotonic) is shared by every vehicle in the tick; once it has
    passed, scans already queued are still read, but nothing is waited for."""
    while True:
        remaining = deadline - time.monotonic()
        try:
            data = frames.get(timeout=remaining) if remaining > 0 else frames.get_nowait()
        except queue.Empty:
            return None
        if data.frame < wanted:
            continue
        if data.frame > wanted:
            with frames.mutex:
                frames.queue.appendleft(data)
            return None
        return data


def collect_frames(sources, wanted, timeout=SENSOR_TIMEOUT_SECONDS):
    """{vehicle: scan measured on frame `wanted`, or None} for one tick.

    `sources` maps each vehicle to its sensor queues in reading order; the last one
    is the vehicle's reading (a degraded vehicle's replacement sensor comes after its
    original, which is drained). All vehicles share one deadline, so a missing scan
    costs the tick at most `timeout` in total and the others are still published."""
    deadline = time.monotonic() + timeout
    result = {}
    for vid, queues in sources.items():
        data = None
        for frames in queues:
            data = frame_for(frames, wanted, deadline)
        result[vid] = data
    return result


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

    def __init__(self, world, blueprints, manifest, vehicles, mounts, traffic=None, driving=True):
        self.world, self.blueprints, self.manifest = world, blueprints, manifest
        self.traffic = traffic  # callable returning the synchronous Traffic Manager
        self.vehicles = {vid: (actor, sensor) for vid, actor, sensor, _ in vehicles}
        self.mounts = mounts
        self.props, self.dropout, self.degraded = {}, set(), {}
        self.obstacles = {}  # vid -> {"manual", "braking", "stopped", "confirmed", "expected"}
        self.pending_clears = {}  # vid -> (prop, expected, handed back, home) until CLEARED verified
        self._unsettled = []  # (vid, state, key, previous) changed this tick; kept if verified
        self._unconfirmed = {}  # vid -> {"DEGRADATION"|"DROPOUT": event not yet verified}
        self.orphans = []  # actors a rollback could not destroy; teardown still removes them
        self.pending_resume = set()  # sensor recovered, car not yet handed back (retry finishes)
        self.held_homes = {}  # vid -> pre-inject pose of a parked car a clear had to hold
        self.driving = driving  # DRIVE=1: cars cruise on autopilot; otherwise parked
        self.last_target = None  # last vehicle an inject/clear named (SPECTATOR=auto)

    def active(self, vid):
        return vid in self.obstacles

    def advance(self, frame, simulation_seconds):
        return []  # road obstruction changes come from control(), not a schedule

    def _gap(self, vid, placed=None):
        """Geometric ground truth: sensor to the obstacle's near face along the heading.

        `placed` is the spawn location: a just-spawned actor reports the origin until
        the next tick in synchronous mode."""
        actor, _ = self.vehicles[vid]
        prop = self.props[vid]
        t = actor.get_transform()
        sensor = t.transform(carla.Location(x=self.mounts[vid]["x"]))
        p = placed if placed is not None else prop.get_transform().location
        return gap_to_face((sensor.x, sensor.y), t.rotation.yaw, (p.x, p.y),
                           prop.bounding_box.extent.x)

    def confirm(self, vid, event):
        """The tick that recorded this vehicle's state-change line was verified."""
        if event == "INJECTED" and vid in self.obstacles:
            self.obstacles[vid]["confirmed"] = True
        elif event == "CLEARED":
            self.pending_clears.pop(vid, None)
        else:
            kind = UNCONFIRMED_KIND.get(event)
            if kind is not None and self._unconfirmed.get(vid, {}).get(kind) == event:
                del self._unconfirmed[vid][kind]

    def settle_reactions(self, verified, discard=frozenset()):
        """After the tick: keep this tick's reaction flags only if it was verified and
        no scenario change to that vehicle overrode the reaction (`discard`); otherwise
        restore them so the reactions are produced again next tick."""
        for vid, state, key, previous in self._unsettled:
            if not verified or vid in discard:
                state[key] = previous
        self._unsettled = []

    def _set(self, vid, state, key, value):
        self._unsettled.append((vid, state, key, state.get(key, False)))
        state[key] = value

    def control(self, vid, distance, frame, simulation_seconds, measured_frame=None):
        """Slow and stop an obstructed car from its own measured distance and speed.

        Far away the autopilot keeps driving; within SLOW_FROM_METERS the runner takes
        over throttle and brake along a stopping curve. `distance` was measured on
        `measured_frame` (default: the previous frame); `frame` is the frame this
        command executes on. A reading that is missing, invalid (not a finite,
        non-negative number) or older than MAX_READING_AGE_FRAMES is not trusted:
        the car is stopped (fail-safe) and SENSOR_UNTRUSTED is recorded once per
        spell. Returns ground-truth lines for SENSOR_UNTRUSTED, TAKEOVER, BRAKING
        and STOPPED (and SENSOR_RESTORED); each records readingFrame, stateFrame and
        readingStatus. Once the runner has taken over it keeps control: it creeps on
        toward the obstacle while far, and once stopped before it stays stopped."""
        state = self.obstacles.get(vid)
        if state is None:
            return []
        if measured_frame is None and distance is not None:
            measured_frame = frame - 1
        status = reading_status(distance, measured_frame, frame)
        actor, _ = self.vehicles[vid]
        v = actor.get_velocity()
        speed = (v.x * v.x + v.y * v.y) ** 0.5
        wall, lines = datetime.now(timezone.utc), []
        shown = distance if distance is not None and math.isfinite(distance) else None
        def line(event):
            # frame: the confirmed frame this command executes on. readingFrame: where the
            # LiDAR reading came from. stateFrame: the world state (gap, speed) read before
            # the tick.
            return self._line(vid, "LIDAR_OBSTRUCTION", event, "VEHICLE", (None, None), frame,
                              simulation_seconds, wall,
                              {"distanceMeters": self._gap(vid), "measuredMeters": shown,
                               "readingFrame": measured_frame, "stateFrame": frame - 1,
                               "readingStatus": status, "speedMetersPerSecond": round(speed, 2)},
                              prop=self.props[vid])
        if status == "valid":
            if state.get("untrusted"):
                # Readings are trusted again after a fail-safe stop: approach anew, and
                # record the real braking and stop when they happen.
                self._set(vid, state, "untrusted", False)
                self._set(vid, state, "braking", False)
                self._set(vid, state, "stopped", False)
                lines.append(line("SENSOR_RESTORED"))
            command = speed_command(distance, speed)
            if state["stopped"]:
                command = ("drive", 0.0, 1.0)  # stopped before the obstacle: stay stopped
            elif command is None or command[0] == "cruise":
                if not state["manual"]:
                    return lines  # the autopilot still drives
                # The runner has taken over: creep on toward the obstacle.
                command = ("drive", CREEP_THROTTLE if speed < CREEP_MAX_MPS else 0.0, 0.0)
        else:
            command = ("drive", 0.0, 1.0)  # fail-safe: no trusted reading of the obstacle
            if not state.get("untrusted"):
                self._set(vid, state, "untrusted", True)
                lines.append(line("SENSOR_UNTRUSTED"))
        _, throttle, brake = command
        if not state["manual"]:
            actor.set_autopilot(False)
            self._set(vid, state, "manual", True)
            lines.append(line("TAKEOVER"))
        actor.apply_control(carla.VehicleControl(throttle=throttle, brake=brake))
        if brake == 1.0 and not state["braking"]:
            self._set(vid, state, "braking", True)
            lines.append(line("BRAKING"))
        if state["braking"] and not state["stopped"] and speed < 0.1:
            self._set(vid, state, "stopped", True)
            lines.append(line("STOPPED"))
        return lines

    def owned(self):
        return (list(self.props.values()) + [sensor for sensor, _ in self.degraded.values()]
                + list(self.orphans))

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

    def _discard(self, actor):
        """Best-effort cleanup during a rollback: its errors are recorded, never raised,
        so they cannot hide the error that caused the rollback. An actor that is not
        destroyed (exception or False, CARLA's usual failure signal) is kept in
        `orphans`, so the run's teardown still removes it."""
        try:
            if hasattr(actor, "stop"):
                actor.stop()
            if actor.destroy() is False:
                raise RuntimeError(f"destroy returned False for actor {actor.id}")
        except Exception as error:
            self._rollback_errors.append(repr(error))
            self.orphans.append(actor)

    def _hand_back(self, actor, home=None):
        """Return the car to its mode before the scenario: cruising on the autopilot
        (DRIVE=1) or parked (autopilot off, brake on). A parked car is also put back
        where the scenario started (`home`), so the scenario can be rerun on the same
        straight lane without rebuilding the fleet."""
        if self.driving:
            traffic = self.traffic()
            actor.apply_control(carla.VehicleControl(throttle=0.0, brake=0.0))
            actor.set_autopilot(True, traffic.get_port())
            traffic.set_desired_speed(actor, CRUISE_KMH)
        else:
            actor.set_autopilot(False)
            if home is not None:
                actor.set_transform(home)
            actor.apply_control(carla.VehicleControl(throttle=0.0, brake=1.0))

    def _mode(self):
        return "cruise" if self.driving else "parked"

    def _hold(self, actor):
        """Keep a car whose front sensor has failed stopped (autopilot off, brake)."""
        actor.set_autopilot(False)
        actor.apply_control(carla.VehicleControl(throttle=0.0, brake=1.0))

    def _release(self, vid, actor, home=None):
        """Hand the car back after a scenario, unless its sensor has failed: then it stays
        stopped until DEGRADE_END. Returns the mode handed back to, or None if held."""
        if vid in self.degraded:
            self._hold(actor)
            if home is not None:
                self.held_homes[vid] = home  # DEGRADE_END returns a parked car there
            return None
        self._hand_back(actor, home)
        return self._mode()

    def _restore_driving(self, actor):
        """Best effort during a rollback: hand the car back, recording any error."""
        try:
            self._hand_back(actor)
        except Exception as error:
            self._rollback_errors.append(repr(error))

    def _restore_after_failure(self, actor, vid=None):
        try:
            if vid is not None and vid in self.degraded:
                self._hold(actor)  # its sensor has failed: it stays stopped
            elif not self.driving:
                self._hand_back(actor)  # parked fleet: park the car again
        except Exception as error:
            self._rollback_errors.append(repr(error))

    def _again_or_noop(self, vid, kind, event, line, expected):
        """A repeat of a change whose tick was never verified records it again;
        otherwise the repeat is a true no-op."""
        if self._unconfirmed.get(vid, {}).get(kind) == event:
            return line(kind, event, expected)
        return line(kind, "NOOP", expected)

    def apply(self, vid, action, trigger, ids, frame, simulation_seconds):
        self.last_target = vid
        self._rollback_errors = []
        wall = datetime.now(timezone.utc)
        actor, sensor = self.vehicles[vid]
        sensor_x = self.mounts[vid]["x"]
        def line(scenario, event, expected, prop=None):
            return self._line(vid, scenario, event, trigger, ids, frame, simulation_seconds, wall,
                              expected, prop=prop)
        try:
            if action in ("INJECT_SCENARIO", "INJECT_OBSTRUCTION"):
                state = self.obstacles.get(vid)
                if state is not None and state["confirmed"]:
                    return True, line("LIDAR_OBSTRUCTION", "NOOP", {"active": True})
                if state is not None:
                    # Placed, but its tick was never verified: record it again so the
                    # evidence lands on a confirmed frame instead of claiming a no-op.
                    # Placement is kept; the car's pose and gap are measured now.
                    car = actor.get_transform()
                    again = dict(state["expected"], distanceMeters=self._gap(vid),
                                 stateFrame=frame - 1,
                                 vehicle={"x": round(car.location.x, 2),
                                          "y": round(car.location.y, 2),
                                          "yaw": round(car.rotation.yaw, 1)})
                    return True, line("LIDAR_OBSTRUCTION", "INJECTED", again, prop=self.props[vid])
                self.pending_clears.pop(vid, None)
                lane = self.world.get_map().get_waypoint(actor.get_location())
                # Place the obstacle on the straight part of the lane ahead (up to
                # APPROACH_METERS): the runner brakes without steering near the end.
                headings = [lane.transform.rotation.yaw] if lane is not None else []
                for step in range(1, int(APPROACH_METERS) + 1):
                    nxt = lane.next(float(step)) if lane is not None else []
                    if not nxt:
                        break
                    headings.append(nxt[0].transform.rotation.yaw)
                reach = straight_ahead(headings) if headings else 0.0
                if reach < MIN_APPROACH_METERS:
                    return False, line("LIDAR_OBSTRUCTION", "FAILED",
                                       {"error": f"only {reach} m of straight lane ahead"})
                spot = lane.next(reach)[0].transform
                prop = self.world.spawn_actor(
                    self.blueprints.find(PROP_BLUEPRINT),
                    carla.Transform(spot.location, carla.Rotation(yaw=spot.rotation.yaw)))
                self.props[vid] = prop
                start = actor.get_transform()  # a copy: the actor's transform object moves
                home = carla.Transform(
                    carla.Location(x=start.location.x, y=start.location.y, z=start.location.z),
                    carla.Rotation(pitch=start.rotation.pitch, yaw=start.rotation.yaw,
                                   roll=start.rotation.roll))
                try:
                    traffic = self.traffic()
                    held = vid in self.degraded  # failed sensor: the runner keeps it stopped
                    if not held:
                        actor.set_autopilot(True, traffic.get_port())
                    path = [w[0].transform.location for d in (5.0, 10.0, 15.0, 20.0, 25.0)
                            if d < reach and (w := lane.next(d))]
                    if hasattr(traffic, "set_path"):
                        traffic.set_path(actor, path)
                    traffic.set_desired_speed(actor, CRUISE_KMH)
                    loc, car = spot.location, actor.get_transform()
                    expected = {"distanceMeters": self._gap(vid, spot.location),
                                "stateFrame": frame - 1,  # world state read before the tick
                                "sensorAvailable": True, "placedAheadMeters": reach,
                                "obstacle": {"x": round(loc.x, 2), "y": round(loc.y, 2),
                                             "yaw": round(spot.rotation.yaw, 1)},
                                "vehicle": {"x": round(car.location.x, 2),
                                            "y": round(car.location.y, 2),
                                            "yaw": round(car.rotation.yaw, 1)}}
                except BaseException:
                    # A partial inject leaves nothing behind, so a retry injects again
                    # instead of reporting an obstruction that was never fully set up.
                    # The car returns to its mode before the inject (parked or cruising).
                    del self.props[vid]
                    self._discard(prop)
                    self._restore_after_failure(actor, vid)
                    raise
                self.obstacles[vid] = {"manual": held, "braking": False, "stopped": False,
                                       "confirmed": False, "expected": expected, "home": home}
                return True, line("LIDAR_OBSTRUCTION", "INJECTED", expected, prop=prop)
            if action in ("CLEAR_SCENARIO", "CLEAR_OBSTRUCTION"):
                prop = self.props.get(vid)
                if vid not in self.obstacles or prop is None:
                    pending = self.pending_clears.get(vid)
                    if pending is not None:
                        # Removed, but the car was not yet handed back to the autopilot
                        # or the tick was never verified: finish it and record it again.
                        removed, expected, resumed, home = pending
                        if not resumed:
                            expected = dict(expected, handedBackTo=self._release(vid, actor, home))
                            self.pending_clears[vid] = (removed, expected, True, home)
                        return True, line("LIDAR_OBSTRUCTION", "CLEARED", expected, prop=removed)
                    return True, line("LIDAR_OBSTRUCTION", "NOOP", {"active": False})
                if not prop.destroy():
                    return False, line("LIDAR_OBSTRUCTION", "CLEAR_FAILED", {}, prop=prop)
                expected = {"obstructionRemoved": True,
                            "injectionConfirmed": self.obstacles[vid]["confirmed"]}
                # The sign is gone: from here a failure leaves a pending clear that a
                # retry completes (hands the car back) instead of reporting a no-op.
                home = self.obstacles[vid].get("home")
                self.pending_clears[vid] = (prop, expected, False, home)
                del self.props[vid], self.obstacles[vid]
                expected = dict(expected, handedBackTo=self._release(vid, actor, home))
                self.pending_clears[vid] = (prop, expected, True, home)
                return True, line("LIDAR_OBSTRUCTION", "CLEARED", expected, prop=prop)
            if action == "DROPOUT_START":
                if vid in self.dropout:
                    return True, self._again_or_noop(vid, "DROPOUT", "DROPOUT_STARTED", line,
                                                     {"observations": "none"})
                self.dropout.add(vid)
                self._unconfirmed.setdefault(vid, {})["DROPOUT"] = "DROPOUT_STARTED"
                return True, line("DROPOUT", "DROPOUT_STARTED", {"observations": "none"})
            if action == "DROPOUT_END":
                if vid not in self.dropout:
                    return True, self._again_or_noop(vid, "DROPOUT", "DROPOUT_ENDED", line,
                                                     {"observations": "resume"})
                self.dropout.discard(vid)
                self._unconfirmed.setdefault(vid, {})["DROPOUT"] = "DROPOUT_ENDED"
                return True, line("DROPOUT", "DROPOUT_ENDED", {"observations": "resume"})
            if action == "DEGRADE_START":
                if vid in self.degraded:
                    return True, self._again_or_noop(vid, "DEGRADATION", "DEGRADE_STARTED", line,
                                                     {"sensorAvailable": False,
                                                      "distanceMeters": None,
                                                      "stopCommanded": True})
                blueprint = self.blueprints.find("sensor.lidar.ray_cast")
                for key, value in {**LIDAR_ATTRIBUTES, "range": DEGRADED_RANGE_METERS}.items():
                    blueprint.set_attribute(key, value)
                temporary = self.world.spawn_actor(
                    blueprint, carla.Transform(carla.Location(x=sensor_x, z=SENSOR_Z_METERS)),
                    attach_to=actor)
                try:
                    frames = queue.Queue()
                    temporary.listen(frames.put)
                    # A car whose front sensor has failed stops until the sensor recovers.
                    self._hold(actor)
                    if vid in self.obstacles:  # the runner owns an obstructed car from now
                        self.obstacles[vid]["manual"] = True
                except BaseException:
                    self._discard(temporary)  # a partial degrade leaves no sensor behind
                    if vid not in self.obstacles:
                        self._restore_driving(actor)
                    raise
                self.degraded[vid] = (temporary, frames)
                self._unconfirmed.setdefault(vid, {})["DEGRADATION"] = "DEGRADE_STARTED"
                return True, line("DEGRADATION", "DEGRADE_STARTED",
                                  {"sensorAvailable": False, "distanceMeters": None,
                                   "stopCommanded": True})
            if action == "DEGRADE_END":
                # handedBackTo: the mode commanded on recovery; None while an obstruction
                # keeps the car with the runner.
                resumed = {"sensorAvailable": True,
                           "handedBackTo": None if vid in self.obstacles else self._mode()}
                entry = self.degraded.get(vid)
                if entry is None:
                    if vid in self.pending_resume:  # sensor gone, car not yet handed back
                        if vid not in self.obstacles:  # an obstruction since: runner keeps it
                            self._hand_back(actor, self.held_homes.pop(vid, None))
                        self.pending_resume.discard(vid)
                        return True, line("DEGRADATION", "DEGRADE_ENDED", resumed)
                    return True, self._again_or_noop(vid, "DEGRADATION", "DEGRADE_ENDED", line,
                                                     resumed)
                ground = line("DEGRADATION", "DEGRADE_ENDED", resumed)
                entry[0].stop()
                if entry[0].destroy() is False:
                    raise RuntimeError(f"destroy returned False for sensor {entry[0].id}")
                del self.degraded[vid]  # only once the sensor is gone, so a retry can finish
                self._unconfirmed.setdefault(vid, {})["DEGRADATION"] = "DEGRADE_ENDED"
                if vid not in self.obstacles:  # an obstructed car stays with the runner
                    self.pending_resume.add(vid)
                    # cruising (DRIVE=1) or parked again, back where a held scenario began
                    self._hand_back(actor, self.held_homes.get(vid))
                    self.held_homes.pop(vid, None)
                    self.pending_resume.discard(vid)
                return True, ground
        except RuntimeError as error:
            failed = {"error": str(error)}
            if self._rollback_errors:
                failed["rollbackErrors"] = list(self._rollback_errors)
            return False, line(action, "FAILED", failed)
        raise ValueError(f"unknown action {action}")


MAX_READING_AGE_FRAMES = 3  # 0.3 s at 10 Hz: older readings are not trusted
CREEP_THROTTLE = 0.3  # after a takeover, far from the obstacle: approach slowly
CREEP_MAX_MPS = 5.0
OVERRIDING_EVENTS = ("INJECTED", "CLEARED")  # changes that take over the car's control
UNCONFIRMED_KIND = {"DEGRADE_STARTED": "DEGRADATION", "DEGRADE_ENDED": "DEGRADATION",
                    "DROPOUT_STARTED": "DROPOUT", "DROPOUT_ENDED": "DROPOUT"}


def reading_status(distance, measured_frame, frame):
    """'valid', 'missing', 'invalid' or 'stale' for a front LiDAR reading used on `frame`."""
    if distance is None or measured_frame is None:
        return "missing"
    if type(distance) not in (int, float) or not math.isfinite(distance) or distance < 0:
        return "invalid"
    if frame - measured_frame > MAX_READING_AGE_FRAMES:
        return "stale"
    return "valid"


def warm_up(world, frame_queues):
    """Tick WARMUP_TICKS frames before the UTC anchor, then drop the scans the
    sensors queued meanwhile, so no warm-up scan is read as a live frame."""
    for _ in range(WARMUP_TICKS):
        world.tick()
    for frames in frame_queues:
        while not frames.empty():
            frames.get_nowait()


def destroy_actors(client, to_stop, everything):
    """Stop each sensor (a failing stop is recorded, not raised), then destroy every
    actor in one batch, so one bad sensor cannot leave the fleet in the world.
    Returns the error messages."""
    errors = []
    for sensor in to_stop:
        try:
            sensor.stop()
        except Exception as error:
            errors.append(f"stop {sensor.id}: {error!r}")
    destroyed = client.apply_batch_sync([carla.command.DestroyActor(a.id) for a in everything], True)
    return errors + [r.error for r in destroyed if r.error]


def apply_and_tick(world, scenario_world, controls, steps, truth, next_frame, next_seconds,
                   vehicle_lines=()):
    """Apply this tick's changes, tick, then confirm them.

    Timeline steps go first; a vehicle a step touched takes no HTTP change this
    tick. Only once world.tick() has completed and produced `next_frame`, the
    frame the changes were applied for, are their effects written to the ground
    truth and the HTTP actions reported SUCCEEDED. If the tick raises or lands on
    another frame, nothing is recorded as confirmed and each action is FAILED;
    a raised error propagates. Returns the frame the tick produced.

    `vehicle_lines` are the vehicles' own reactions computed for this tick (TAKEOVER,
    BRAKING, STOPPED); they are written under the same rule, and if the tick is not
    verified they are produced again next tick. A verified INJECTED or CLEARED line
    confirms that change, so only then is a repeat a true no-op.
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
    settle = getattr(scenario_world, "settle_reactions", None)
    try:
        wanted = world.tick()
    except BaseException:
        if settle is not None:
            settle(False)
        for vid, control, change, _, ground in applied:
            if control is not None:
                control.complete(change, False, json.loads(ground),
                                 world_active=scenario_world.active(vid))
        raise
    verified = wanted == next_frame
    # An inject or clear on this tick takes over the car's control after control()
    # ran (CLEAR hands it back, INJECT sets the autopilot and path), so that
    # vehicle's reaction did not run on this frame: drop it and produce it again
    # next tick. Degrade holds or hands back the car itself and, for an obstructed
    # car, gives the runner control (control() then brakes it as untrusted), so its
    # reaction lines stay valid; dropout does not touch the car's control.
    changed = {vid for vid, _, _, ok, ground in applied
               if ok and json.loads(ground).get("event") in OVERRIDING_EVENTS}
    if settle is not None:
        settle(verified, changed)
    confirm = getattr(scenario_world, "confirm", None)
    if verified:
        for ground in vehicle_lines:
            if json.loads(ground).get("vehicleId") not in changed:
                truth.write(ground)
    for vid, control, change, ok, ground in applied:
        if ok and verified:
            truth.write(ground)
            event = json.loads(ground).get("event")
            if confirm is not None and (event in ("INJECTED", "CLEARED")
                                        or event in UNCONFIRMED_KIND):
                confirm(vid, event)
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
    spawn_indices = [int(i) for i in env("SPAWN_POINTS", "1,88,105").split(",")]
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
    else:
        ensure_not_per_vehicle(os.path.dirname(state_path) or ".")  # no mixed modes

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

    def traffic_manager():
        nonlocal traffic
        if traffic is None:
            traffic = client.get_trafficmanager()
            traffic.set_synchronous_mode(True)
            traffic.set_random_device_seed(seed)
        return traffic

    try:
        settings = world.get_settings()
        settings.synchronous_mode = True
        settings.fixed_delta_seconds = FIXED_DELTA_SECONDS
        world.apply_settings(settings)
        if drive or control_base is not None or timeline:
            traffic_manager()  # created up front: creating it mid-run delays an action reply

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
                actor.set_autopilot(True, traffic_manager().get_port())

        warm_up(world, [frames for _, _, _, frames in vehicles])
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
        scenario_world = ScenarioWorld(world, blueprints, manifest, vehicles, mounts, traffic_manager,
                                       driving=drive)
        measured = {vid: None for vid in VEHICLE_IDS}  # last (front distance, frame measured on)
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
                # An obstructed car slows/stops from its own reading; those events are
                # recorded only once this tick is verified.
                reactions = []
                for vid in VEHICLE_IDS:
                    distance, measured_frame = measured[vid] or (None, None)
                    reactions += scenario_world.control(vid, distance, next_frame, next_seconds,
                                                        measured_frame=measured_frame)
                wanted = apply_and_tick(world, scenario_world, controls, now, truth,
                                        next_frame, next_seconds, vehicle_lines=reactions)
                watched = camera_target(spectator, scenario_world.last_target)
                if watched is not None:
                    follow(world, next(a for v, a, _, _ in vehicles if v == watched))
                elapsed_simulation = world.get_snapshot().timestamp.elapsed_seconds - simulation_origin
                if duration > 0 and elapsed_simulation > duration:
                    break
                scans = collect_frames(
                    {vid: [frames] + ([scenario_world.frames_for(vid, frames)]
                                      if vid in scenario_world.degraded else [])
                     for vid, _, _, frames in vehicles}, wanted)
                for vid, actor, _, frames in vehicles:
                    data = scans[vid]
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
                            lidar = observation["lidar"]
                            # (distance or None when unavailable, frame it was measured on)
                            measured[vid] = (lidar["distanceMeters"] if lidar["sensorAvailable"]
                                             else None, observation["frame"])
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
            errors = destroy_actors(
                client, sensors + [a for a in scenario_owned if a.type_id.startswith("sensor.")],
                everything)
            summary["cleanup"] = {"owned": len(everything), "scenarioActors": len(scenario_owned),
                                  "errors": errors}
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
