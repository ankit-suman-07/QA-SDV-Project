"""Road obstruction in ScenarioWorld: a fixed obstacle in the target's lane, approached,
slowed for and stopped before; clear removes it and the car drives on. Fake CARLA."""

import json
import math
import types

import pytest

import test_scenario_world as base  # installs the carla stub and fixtures
import fleet_runner
from approach import APPROACH_METERS, CRUISE_KMH


class Loc:
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.x, self.y, self.z = x, y, z


class Rot:
    def __init__(self, pitch=0.0, yaw=0.0, roll=0.0):
        self.pitch, self.yaw, self.roll = pitch, yaw, roll


class Tf:
    def __init__(self, location, rotation=None):
        self.location, self.rotation = location, rotation or Rot()

    def transform(self, local):  # local -> world for a yaw-only transform
        h = math.radians(self.rotation.yaw)
        return Loc(self.location.x + local.x * math.cos(h) - local.y * math.sin(h),
                   self.location.y + local.x * math.sin(h) + local.y * math.cos(h))


class Control:
    def __init__(self, throttle=0.0, brake=0.0, steer=0.0):
        self.throttle, self.brake = throttle, brake


FAKE = types.SimpleNamespace(Location=Loc, Rotation=Rot, Transform=Tf, VehicleControl=Control)


class Car:
    def __init__(self, actor_id, x):
        self.id, self.type_id, self.bounding_box = actor_id, "vehicle", None
        self.tf, self.speed = Tf(Loc(x, 0.0)), 8.0
        self.autopilot, self.controls, self.destroyed = True, [], False

    def get_location(self):
        return self.tf.location

    def get_transform(self):
        return self.tf

    def get_velocity(self):
        return Loc(self.speed, 0.0)

    def set_autopilot(self, on, port=None):
        self.autopilot = on

    def apply_control(self, control):
        self.controls.append(control)

    def set_transform(self, tf):
        self.tf = tf


class Prop:
    def __init__(self, actor_id, tf):
        self.id, self.tf, self.destroyed, self.type_id = actor_id, tf, False, "static.prop"
        self.bounding_box = types.SimpleNamespace(location=Loc(), extent=Loc(1.19, 1.44, 1.78))

    def get_transform(self):
        return self.tf

    def destroy(self):
        self.destroyed = True
        return True

    def listen(self, callback):  # the degraded LiDAR is spawned by the same world
        pass

    def stop(self):
        pass


class Waypoint:
    bend_at = None  # metres from the car where the lane turns 90 degrees

    def __init__(self, x, origin=None):
        self.origin = x if origin is None else origin
        bent = self.bend_at is not None and x - self.origin > self.bend_at
        self.transform = Tf(Loc(x, 0.0), Rot(yaw=90.0 if bent else 0.0))

    def next(self, d):
        return [Waypoint(self.transform.location.x + d, self.origin)]


class World:
    def __init__(self, lane=True):
        self.spawned, self.lane = [], lane

    def get_map(self):
        return types.SimpleNamespace(
            get_waypoint=lambda loc: Waypoint(loc.x) if self.lane else None)

    def spawn_actor(self, blueprint, tf, attach_to=None):
        prop = Prop(200 + len(self.spawned), tf)
        self.spawned.append((prop, attach_to))
        return prop


class Traffic:
    def __init__(self):
        self.speeds, self.paths = {}, {}

    def get_port(self):
        return 8000

    def set_desired_speed(self, actor, kmh):
        self.speeds[actor.id] = kmh

    def set_path(self, actor, path):
        self.paths[actor.id] = [round(p.x, 1) for p in path]


@pytest.fixture
def sw(monkeypatch):
    monkeypatch.setattr(fleet_runner, "carla", FAKE)
    cars = [(f"vehicle-00{n}", Car(n, 100.0 * n), types.SimpleNamespace(id=n + 3), None)
            for n in (1, 2, 3)]
    traffic = Traffic()
    world = fleet_runner.ScenarioWorld(World(), base.Blueprints(), base.MANIFEST, cars,
                                       {v: {"x": 2.4} for v, *_ in cars}, lambda: traffic)
    world.tm = traffic
    world.car = dict((v, a) for v, a, _, _ in cars)
    return world


def event(raw):
    return json.loads(raw)


def test_inject_places_a_fixed_obstacle_in_the_lane_ahead(sw):
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    truth = event(raw)
    prop, parent = sw.world.spawned[0]
    assert ok and truth["event"] == "INJECTED" and parent is None          # not attached
    assert prop.tf.location.x == 200.0 + APPROACH_METERS
    # sensor at 202.4, obstacle centre 230, near face 1.19 m closer
    assert truth["expected"]["distanceMeters"] == pytest.approx(230 - 1.19 - 202.4)
    assert sw.active("vehicle-002") and sw.car["vehicle-002"].autopilot
    assert sw.tm.speeds[2] == CRUISE_KMH and sw.tm.paths[2] == [205.0, 210.0, 215.0, 220.0, 225.0]


def test_the_runner_takes_over_slows_then_brakes_and_stops(sw):
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    car = sw.car["vehicle-002"]
    assert sw.control("vehicle-002", 25.0, 2, 10.1) == [] and car.autopilot   # still cruising
    lines = sw.control("vehicle-002", 12.0, 3, 10.2)                          # 8 m/s too fast
    assert [event(l)["event"] for l in lines] == ["TAKEOVER"] and not car.autopilot
    assert car.controls[-1].throttle == 0.0 and 0 < car.controls[-1].brake < 1
    car.tf.location.x = 222.0
    lines = sw.control("vehicle-002", 3.8, 4, 10.3)
    assert [event(l)["event"] for l in lines] == ["BRAKING"] and car.controls[-1].brake == 1.0
    car.speed = 0.0
    stop = event(sw.control("vehicle-002", 3.6, 5, 10.4)[0])
    assert stop["event"] == "STOPPED" and stop["expected"]["measuredMeters"] == 3.6
    assert stop["expected"]["distanceMeters"] == pytest.approx(230 - 1.19 - 224.4)
    assert sw.control("vehicle-002", 3.6, 6, 10.5) == []                      # reported once


def test_injection_records_vehicle_and_obstacle_pose(sw):
    raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)[1]
    expected = event(raw)["expected"]
    assert expected["vehicle"] == {"x": 200.0, "y": 0.0, "yaw": 0.0}
    assert expected["obstacle"] == {"x": 230.0, "y": 0.0, "yaw": 0.0}


def test_clear_removes_the_obstacle_and_the_car_drives_on(sw):
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    sw.control("vehicle-002", 3.0, 2, 10.1)
    assert not sw.car["vehicle-002"].autopilot
    ok, raw = sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("c", "t"), 3, 10.2)
    car = sw.car["vehicle-002"]
    assert ok and event(raw)["event"] == "CLEARED" and sw.world.spawned[0][0].destroyed
    assert not sw.active("vehicle-002") and car.autopilot and car.controls[-1].brake == 0.0
    assert sw.tm.speeds[2] == CRUISE_KMH and sw.owned() == []
    assert sw.control("vehicle-002", 3.0, 4, 10.3) == []                    # no longer steered


def test_only_the_target_car_is_steered(sw):
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    assert sw.control("vehicle-001", 3.0, 2, 10.1) == []
    assert sw.car["vehicle-001"].controls == [] and 1 not in sw.tm.speeds


def test_repeat_inject_and_clear_without_obstacle_are_noops(sw):
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    sw.confirm("vehicle-002", "INJECTED")  # the inject's tick was verified
    assert event(sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)[1])["event"] == "NOOP"
    assert event(sw.apply("vehicle-003", "CLEAR_SCENARIO", "ACTION", ("c", "t"), 2, 10.1)[1])["event"] == "NOOP"
    assert len(sw.world.spawned) == 1


def test_no_lane_ahead_fails_without_spawning(sw):
    sw.world.lane = False
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    assert not ok and event(raw)["event"] == "FAILED" and sw.world.spawned == []


def test_obstacle_goes_where_the_lane_stops_being_straight(sw, monkeypatch):
    monkeypatch.setattr(Waypoint, "bend_at", 18.0)
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    assert ok and event(raw)["expected"]["placedAheadMeters"] == 18.0
    assert sw.world.spawned[0][0].tf.location.x == 218.0
    assert sw.tm.paths[2] == [205.0, 210.0, 215.0]


def test_too_little_straight_lane_fails_without_spawning(sw, monkeypatch):
    monkeypatch.setattr(Waypoint, "bend_at", 8.0)
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    assert not ok and event(raw)["event"] == "FAILED" and sw.world.spawned == []


def test_injection_distance_uses_the_placed_location_not_the_unticked_actor(sw):
    def spawn_at_origin(blueprint, tf, attach_to=None):  # CARLA before the next tick
        prop = Prop(300, Tf(Loc(0.0, 0.0)))
        sw.world.spawned.append((prop, attach_to))
        return prop
    sw.world.spawn_actor = spawn_at_origin
    raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)[1]
    assert event(raw)["expected"]["distanceMeters"] == pytest.approx(230 - 1.19 - 202.4)


def test_the_last_targeted_vehicle_is_remembered(sw):
    assert sw.last_target is None
    sw.apply("vehicle-003", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    assert sw.last_target == "vehicle-003"
    sw.apply("vehicle-001", "CLEAR_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)  # even a no-op
    assert sw.last_target == "vehicle-001"


def test_a_failed_inject_is_rolled_back_so_a_retry_really_injects(sw):
    def broken():
        raise RuntimeError("traffic manager unavailable")
    working, sw.traffic = sw.traffic, broken
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    first_prop = sw.world.spawned[0][0]
    assert not ok and event(raw)["event"] == "FAILED"
    assert not sw.active("vehicle-002") and first_prop.destroyed and "vehicle-002" not in sw.props
    sw.traffic = working
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)
    assert ok and event(raw)["event"] == "INJECTED" and sw.active("vehicle-002")
    assert len(sw.world.spawned) == 2


def test_an_unconfirmed_inject_is_recorded_again_instead_of_a_noop(sw):
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)  # tick not verified
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)
    assert ok and event(raw)["event"] == "INJECTED" and len(sw.world.spawned) == 1
    sw.confirm("vehicle-002", "INJECTED")
    assert event(sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("c", "t"), 3, 10.2)[1])["event"] == "NOOP"


def test_vehicle_reactions_return_after_an_unverified_tick(sw):
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    sw.confirm("vehicle-002", "INJECTED")
    assert [event(l)["event"] for l in sw.control("vehicle-002", 12.0, 2, 10.1)] == ["TAKEOVER"]
    sw.settle_reactions(False)                       # that tick was not verified
    assert [event(l)["event"] for l in sw.control("vehicle-002", 12.0, 3, 10.2)] == ["TAKEOVER"]
    sw.settle_reactions(True)
    assert sw.control("vehicle-002", 12.0, 4, 10.3) == []


def test_a_re_recorded_inject_measures_the_car_at_its_own_frame(sw):
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    sw.car["vehicle-002"].tf.location.x = 210.0
    expected = event(sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)[1])["expected"]
    assert expected["vehicle"]["x"] == 210.0 and expected["obstacle"]["x"] == 230.0
    assert expected["distanceMeters"] == pytest.approx(230 - 1.19 - 212.4)


def test_an_unconfirmed_clear_is_recorded_again_instead_of_a_noop(sw):
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    sw.confirm("vehicle-002", "INJECTED")
    assert event(sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)[1])["event"] == "CLEARED"
    ok, raw = sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("c", "t"), 3, 10.2)  # tick not verified
    assert ok and event(raw)["event"] == "CLEARED" and not sw.active("vehicle-002")
    sw.confirm("vehicle-002", "CLEARED")
    assert event(sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("d", "t"), 4, 10.3)[1])["event"] == "NOOP"


def test_clearing_an_inject_that_was_never_confirmed_says_so(sw):
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    cleared = event(sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)[1])
    assert cleared["event"] == "CLEARED" and cleared["expected"]["injectionConfirmed"] is False


# --- review of #81: untrusted readings, rollback/retry, measurement vs execution frame ---

def _obstructed(sw):
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    sw.confirm("vehicle-002", "INJECTED")
    return sw.car["vehicle-002"]


@pytest.mark.parametrize("distance,measured_frame,reason", [
    (None, None, "missing"),             # no reading yet, or the sensor reports unavailable
    (-1.0, 9, "invalid"), (float("nan"), 9, "invalid"),
    (40.0, 5, "stale"),                  # last reading is 5 frames old at frame 10
])
def test_an_untrusted_reading_stops_an_obstructed_car(sw, distance, measured_frame, reason):
    car = _obstructed(sw)
    lines = [event(l) for l in sw.control("vehicle-002", distance, 10, 11.0, measured_frame=measured_frame)]
    assert car.controls[-1].brake == 1.0 and car.controls[-1].throttle == 0.0 and not car.autopilot
    untrusted = next(l for l in lines if l["event"] == "SENSOR_UNTRUSTED")
    assert untrusted["expected"]["readingStatus"] == reason
    assert untrusted["expected"]["readingFrame"] == measured_frame and untrusted["frame"] == 10
    assert untrusted["expected"]["stateFrame"] == 9
    sw.settle_reactions(True)
    later = [event(l)["event"] for l in sw.control("vehicle-002", distance, 11, 11.1,
                                                   measured_frame=measured_frame)]
    assert "SENSOR_UNTRUSTED" not in later                     # recorded once per spell


def test_a_reading_up_to_three_frames_old_is_still_trusted(sw):
    car = _obstructed(sw)
    assert sw.control("vehicle-002", 40.0, 10, 11.0, measured_frame=7) == [] and car.autopilot


def test_reactions_record_the_measurement_frame_apart_from_the_execution_frame(sw):
    _obstructed(sw)
    takeover = event(sw.control("vehicle-002", 12.0, 10, 11.0, measured_frame=8)[0])
    assert takeover["event"] == "TAKEOVER" and takeover["frame"] == 10
    assert takeover["expected"]["readingFrame"] == 8 and takeover["expected"]["readingStatus"] == "valid"
    assert takeover["expected"]["stateFrame"] == 9   # gap and speed: world before this tick


def test_injection_records_the_frame_its_geometry_was_measured_on(sw):
    injected = event(sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 5, 10.0)[1])
    assert injected["frame"] == 5 and injected["expected"]["stateFrame"] == 4
    assert "measurementFrame" not in injected["expected"]


def test_a_clear_that_fails_after_removal_restores_the_car_on_retry(sw):
    car = _obstructed(sw)
    sw.control("vehicle-002", 12.0, 2, 10.1)                   # runner has taken over
    assert not car.autopilot

    def broken():
        raise RuntimeError("traffic manager unavailable")
    working, sw.traffic = sw.traffic, broken
    ok, raw = sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("b", "t"), 3, 10.2)
    assert not ok and event(raw)["event"] == "FAILED" and not sw.active("vehicle-002")
    assert not car.autopilot                                   # not restored yet
    sw.traffic = working
    ok, raw = sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("c", "t"), 4, 10.3)
    assert ok and event(raw)["event"] == "CLEARED" and car.autopilot
    assert sw.tm.speeds[2] == CRUISE_KMH


def test_a_rollback_failure_does_not_hide_the_original_error(sw):
    def broken():
        raise RuntimeError("traffic manager unavailable")
    sw.traffic = broken
    original_spawn = sw.world.spawn_actor

    def spawn_undestroyable(*args, **kwargs):
        prop = original_spawn(*args, **kwargs)
        def fail():
            raise RuntimeError("destroy failed")
        prop.destroy = fail
        return prop
    sw.world.spawn_actor = spawn_undestroyable
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    failed = event(raw)
    assert not ok and failed["expected"]["error"] == "traffic manager unavailable"
    assert "destroy failed" in failed["expected"]["rollbackErrors"][0]
    assert not sw.active("vehicle-002")



class BrokenSpeed(Traffic):
    def set_desired_speed(self, actor, kmh):
        raise RuntimeError("traffic manager rejected the speed")


def test_a_failed_inject_on_a_parked_car_leaves_it_parked(sw):
    sw.driving = False
    car = sw.car["vehicle-002"]
    car.autopilot = False                                   # parked fleet (DRIVE=0)
    sw.traffic = lambda: BrokenSpeed()
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    assert not ok and not sw.active("vehicle-002")
    assert not car.autopilot and car.controls[-1].brake == 1.0


def test_a_clear_on_a_parked_fleet_parks_the_car_again(sw):
    sw.driving = False
    car = sw.car["vehicle-002"]
    car.autopilot = False
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    assert car.autopilot                                    # inject drives it to the obstacle
    ok, raw = sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)
    assert ok and not car.autopilot and car.controls[-1].brake == 1.0


@pytest.mark.parametrize("fails", ["raises", "returns false"])
def test_an_undestroyable_prop_stays_owned_for_teardown(sw, fails):
    sw.traffic = lambda: BrokenSpeed()
    original_spawn = sw.world.spawn_actor

    def spawn(*args, **kwargs):
        prop = original_spawn(*args, **kwargs)
        def destroy():
            if fails == "raises":
                raise RuntimeError("destroy failed")
            return False
        prop.destroy = destroy
        return prop
    sw.world.spawn_actor = spawn
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    prop = sw.world.spawned[0][0]
    assert not ok and event(raw)["expected"]["rollbackErrors"]
    assert prop in sw.owned()                               # teardown still removes it


def test_after_a_fail_safe_stop_a_restored_reading_resumes_the_approach(sw):
    car = _obstructed(sw)
    sw.control("vehicle-002", None, 10, 11.0)                # fail-safe brake
    car.speed = 0.0
    sw.control("vehicle-002", None, 11, 11.1)                # STOPPED, still untrusted
    sw.settle_reactions(True)
    lines = [event(l)["event"] for l in sw.control("vehicle-002", 22.0, 12, 11.2, measured_frame=11)]
    assert "SENSOR_RESTORED" in lines
    assert car.controls[-1].throttle > 0 and car.controls[-1].brake == 0.0   # approaches again
    car.speed = 2.0
    later = [event(l)["event"] for l in sw.control("vehicle-002", 3.8, 13, 11.3, measured_frame=12)]
    assert "BRAKING" in later                                # the real stop is recorded again


def test_a_car_stopped_before_the_obstacle_stays_stopped(sw):
    car = _obstructed(sw)
    sw.control("vehicle-002", 3.8, 10, 11.0)
    car.speed = 0.0
    sw.control("vehicle-002", 3.8, 11, 11.1)                 # STOPPED
    sw.control("vehicle-002", 4.05, 12, 11.2)                # reading noise just above 4 m
    assert car.controls[-1].brake == 1.0 and car.controls[-1].throttle == 0.0



def test_a_non_overriding_change_on_the_same_tick_keeps_the_reaction(sw):
    from scenario_timeline import Step
    car = _obstructed(sw)
    sw.apply("vehicle-002", "DROPOUT_START", "DASHBOARD", (None, None), 2, 10.1)
    sw.confirm("vehicle-002", "DROPOUT_STARTED")
    reactions = sw.control("vehicle-002", None, 10, 11.0)        # untrusted: takeover + brake
    truth = []

    class World:
        def tick(self):
            return 10
    fleet_runner.apply_and_tick(World(), sw, {}, [Step(0.0, "vehicle-002", "DROPOUT_END")],
                                types.SimpleNamespace(write=truth.append), 10, 11.0,
                                vehicle_lines=reactions)
    events = [event(l)["event"] for l in truth]
    assert {"TAKEOVER", "BRAKING", "DROPOUT_ENDED"} <= set(events)
    assert sw.obstacles["vehicle-002"]["manual"] and not car.autopilot   # flags match the car


def test_a_parked_clear_returns_the_car_to_where_the_scenario_started(sw):
    sw.driving = False
    car = sw.car["vehicle-002"]
    car.autopilot = False
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    car.tf.location.x = 226.0                                    # approached and stopped
    sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)
    assert car.tf.location.x == 200.0 and not car.autopilot     # ready to run again
    ok, raw = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("c", "t"), 3, 10.2)
    assert ok and event(raw)["expected"]["placedAheadMeters"] == APPROACH_METERS


def test_teardown_destroys_everything_even_when_a_sensor_cannot_stop(monkeypatch):
    monkeypatch.setattr(fleet_runner, "carla", types.SimpleNamespace(
        command=types.SimpleNamespace(DestroyActor=lambda actor_id: actor_id)))

    class Stuck:
        id = 7
        def stop(self):
            raise RuntimeError("stop failed")

    class Ok:
        id = 8
        def stop(self):
            pass

    batches = []

    class Client:
        def apply_batch_sync(self, commands, sync):
            batches.append(list(commands))
            return [types.SimpleNamespace(error="") for _ in commands]

    errors = fleet_runner.destroy_actors(Client(), [Stuck(), Ok()], [Stuck(), Ok(), types.SimpleNamespace(id=9)])
    assert batches == [[7, 8, 9]] and any("stop failed" in e for e in errors)



# --- a sensor fault stops the car; recovery lets it continue in its own mode ---

def test_a_sensor_fault_stops_the_car_and_recovery_lets_it_drive_on(sw):
    car = sw.car["vehicle-002"]
    ok, raw = sw.apply("vehicle-002", "DEGRADE_START", "TIMELINE", (None, None), 1, 10.0)
    assert ok and event(raw)["expected"]["stopCommanded"] is True
    assert not car.autopilot and car.controls[-1].brake == 1.0
    ok, raw = sw.apply("vehicle-002", "DEGRADE_END", "TIMELINE", (None, None), 2, 10.1)
    assert ok and car.autopilot and sw.tm.speeds[2] == CRUISE_KMH
    assert event(raw)["expected"]["handedBackTo"] == "cruise"


def test_a_parked_car_stays_parked_after_a_sensor_fault(sw):
    sw.driving = False
    car = sw.car["vehicle-002"]
    car.autopilot = False
    sw.apply("vehicle-002", "DEGRADE_START", "TIMELINE", (None, None), 1, 10.0)
    car.autopilot = True                                     # something moved it meanwhile
    car.apply_control(FAKE.VehicleControl(throttle=0.5))
    ok, raw = sw.apply("vehicle-002", "DEGRADE_END", "TIMELINE", (None, None), 2, 10.1)
    assert not car.autopilot and car.controls[-1].brake == 1.0  # recovery parks it again
    assert event(raw)["expected"]["handedBackTo"] == "parked"


def test_sensor_recovery_leaves_an_obstructed_car_with_the_runner(sw):
    car = _obstructed(sw)
    sw.apply("vehicle-002", "DEGRADE_START", "TIMELINE", (None, None), 2, 10.1)
    sw.apply("vehicle-002", "DEGRADE_END", "TIMELINE", (None, None), 3, 10.2)
    assert not car.autopilot          # the obstruction still holds; control() drives it


def test_a_failed_hand_back_after_sensor_recovery_is_finished_by_the_retry(sw):
    car = sw.car["vehicle-002"]
    sw.apply("vehicle-002", "DEGRADE_START", "TIMELINE", (None, None), 1, 10.0)
    working, sw.traffic = sw.traffic, lambda: BrokenSpeed()
    ok, _ = sw.apply("vehicle-002", "DEGRADE_END", "TIMELINE", (None, None), 2, 10.1)
    assert not ok and "vehicle-002" not in sw.degraded          # the sensor is gone
    sw.traffic = working
    ok, raw = sw.apply("vehicle-002", "DEGRADE_END", "TIMELINE", (None, None), 3, 10.2)
    assert ok and event(raw)["event"] == "DEGRADE_ENDED" and car.autopilot
    assert sw.tm.speeds[2] == CRUISE_KMH          # the hand-back was completed by the retry



def test_an_obstruction_clear_keeps_a_car_with_a_failed_sensor_stopped(sw):
    car = _obstructed(sw)
    sw.apply("vehicle-002", "DEGRADE_START", "TIMELINE", (None, None), 2, 10.1)
    ok, raw = sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("b", "t"), 3, 10.2)
    assert ok and event(raw)["event"] == "CLEARED"
    assert not car.autopilot and car.controls[-1].brake == 1.0   # still no front sensor
    sw.apply("vehicle-002", "DEGRADE_END", "TIMELINE", (None, None), 4, 10.3)
    assert car.autopilot                                          # now it drives on


def test_an_inject_on_a_car_with_a_failed_sensor_does_not_drive_it(sw):
    car = sw.car["vehicle-002"]
    sw.apply("vehicle-002", "DEGRADE_START", "TIMELINE", (None, None), 1, 10.0)
    ok, _ = sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 2, 10.1)
    assert ok and sw.active("vehicle-002") and not car.autopilot
    assert sw.obstacles["vehicle-002"]["manual"]                  # the runner owns the car


def test_an_obstructed_car_is_not_stuck_after_a_short_sensor_fault(sw):
    car = _obstructed(sw)
    sw.apply("vehicle-002", "DEGRADE_START", "TIMELINE", (None, None), 2, 10.1)
    sw.apply("vehicle-002", "DEGRADE_END", "TIMELINE", (None, None), 3, 10.2)
    car.speed = 0.0
    sw.control("vehicle-002", 25.0, 4, 10.3)                     # valid, far: approach again
    assert car.controls[-1].throttle > 0 and car.controls[-1].brake == 0.0


def test_the_resume_retry_leaves_a_newly_obstructed_car_with_the_runner(sw):
    sw.driving = False
    car = sw.car["vehicle-002"]
    car.autopilot = False
    sw.apply("vehicle-002", "DEGRADE_START", "TIMELINE", (None, None), 1, 10.0)
    original = car.set_autopilot
    def fail_once(on, port=None):
        car.set_autopilot = original
        raise RuntimeError("autopilot call failed")
    car.set_autopilot = fail_once
    ok, _ = sw.apply("vehicle-002", "DEGRADE_END", "TIMELINE", (None, None), 2, 10.1)
    assert not ok                                                 # hand-back failed, sensor gone
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 3, 10.2)
    assert car.autopilot                                          # driving to the obstacle
    ok, raw = sw.apply("vehicle-002", "DEGRADE_END", "TIMELINE", (None, None), 4, 10.3)
    assert ok and car.autopilot                                   # retry did not park it
    assert event(raw)["expected"]["handedBackTo"] is None


def test_a_failed_degrade_start_hands_a_driving_car_back(sw):
    car = sw.car["vehicle-002"]
    real_spawn = sw.world.spawn_actor

    def spawn_then_listen_fails(*args, **kwargs):
        actor = real_spawn(*args, **kwargs)
        def listen(callback):
            raise RuntimeError("listen failed")
        actor.listen = listen
        return actor
    sw.world.spawn_actor = spawn_then_listen_fails
    ok, _ = sw.apply("vehicle-002", "DEGRADE_START", "TIMELINE", (None, None), 1, 10.0)
    assert not ok and "vehicle-002" not in sw.degraded
    assert car.autopilot and sw.tm.speeds[2] == CRUISE_KMH       # back to cruising


def test_a_parked_car_held_by_a_fault_goes_home_when_the_sensor_recovers(sw):
    sw.driving = False
    car = sw.car["vehicle-002"]
    car.autopilot = False
    sw.apply("vehicle-002", "INJECT_SCENARIO", "ACTION", ("a", "t"), 1, 10.0)
    car.tf.location.x = 226.0                                    # approached the obstacle
    sw.apply("vehicle-002", "DEGRADE_START", "TIMELINE", (None, None), 2, 10.1)
    ok, raw = sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("b", "t"), 3, 10.2)
    assert ok and event(raw)["expected"]["handedBackTo"] is None  # held: sensor still failed
    assert car.tf.location.x == 226.0
    sw.apply("vehicle-002", "DEGRADE_END", "TIMELINE", (None, None), 4, 10.3)
    assert car.tf.location.x == 200.0 and not car.autopilot     # home, parked: rerunnable


def test_a_cleared_car_records_the_mode_it_was_handed_back_to(sw):
    _obstructed(sw)
    ok, raw = sw.apply("vehicle-002", "CLEAR_SCENARIO", "ACTION", ("b", "t"), 2, 10.1)
    assert ok and event(raw)["expected"]["handedBackTo"] == "cruise"
