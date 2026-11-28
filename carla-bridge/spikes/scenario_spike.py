"""THROWAWAY spike (Task 1): does the LiDAR see a prop attached to its own car,
and does a sensor pitched +90 deg return empty scans? Deleted in Task 5."""
import os
import queue

import carla

from front_lidar import extract_front
from fleet_runner import LIDAR_ATTRIBUTES, SENSOR_Z_METERS

PROP = os.getenv("PROP", "static.prop.streetbarrier")
OFFSET = float(os.getenv("OFFSET", "3.0"))


def scan(world, frames, n):
    out = []
    for _ in range(n):
        f = world.tick()
        while True:
            d = frames.get(timeout=2.0)
            if d.frame >= f:
                break
        r = extract_front(bytes(d.raw_data))
        out.append((r.distance_meters, r.reason))
    return out


def main():
    client = carla.Client(os.getenv("CARLA_HOST", "host.docker.internal"), 2000)
    client.set_timeout(30.0)
    world = client.get_world()
    original = world.get_settings()
    s = world.get_settings()
    s.synchronous_mode, s.fixed_delta_seconds = True, 0.1
    world.apply_settings(s)
    tm = client.get_trafficmanager()
    tm.set_synchronous_mode(True)
    lib = world.get_blueprint_library()
    actors = []
    try:
        car = world.spawn_actor(lib.find("vehicle.tesla.model3"), world.get_map().get_spawn_points()[1])
        actors.append(car)
        bp = lib.find("sensor.lidar.ray_cast")
        for k, v in LIDAR_ATTRIBUTES.items():
            bp.set_attribute(k, v)
        box = car.bounding_box
        sx = box.location.x + box.extent.x
        sensor = world.spawn_actor(bp, carla.Transform(carla.Location(x=sx, z=SENSOR_Z_METERS)), attach_to=car)
        actors.append(sensor)
        frames = queue.Queue()
        sensor.listen(frames.put)
        for _ in range(5):
            world.tick()
        print("baseline", scan(world, frames, 3))
        pbp = lib.find(PROP)
        prop = world.spawn_actor(pbp, carla.Transform(carla.Location(x=sx + OFFSET, z=SENSOR_Z_METERS - 1.0)),
                                 attach_to=car)
        actors.append(prop)
        world.tick()
        ext = prop.bounding_box.extent
        print("prop", prop.id, prop.type_id, "extent", round(ext.x, 2), round(ext.y, 2), round(ext.z, 2),
              "bboxloc", round(prop.bounding_box.location.x, 2), round(prop.bounding_box.location.z, 2))
        print("expected~", round(OFFSET - ext.x + prop.bounding_box.location.x, 2))
        print("parked", scan(world, frames, 10))
        car.set_autopilot(True, tm.get_port())
        res = scan(world, frames, 60)
        print("driving", res[-20:], "speed", round(car.get_velocity().length(), 1))
        for rng, pitch in (("1.0", 90), ("0.5", 0), ("1.0", 0)):
            b2 = lib.find("sensor.lidar.ray_cast")
            for k, v in {**LIDAR_ATTRIBUTES, "range": rng}.items():
                b2.set_attribute(k, v)
            s2 = world.spawn_actor(b2, carla.Transform(carla.Location(x=sx, z=SENSOR_Z_METERS), carla.Rotation(pitch=pitch)), attach_to=car)
            q2 = queue.Queue(); s2.listen(q2.put)
            print("swap range", rng, "pitch", pitch, scan(world, q2, 5))
            s2.stop(); s2.destroy()
        prop.destroy()
        actors.remove(prop)
        world.tick()
        print("restored", scan(world, frames, 5))
    finally:
        for a in actors[::-1]:
            if hasattr(a, "stop"):
                try:
                    a.stop()
                except RuntimeError:
                    pass
            a.destroy()
        tm.set_synchronous_mode(False)
        world.apply_settings(original)


if __name__ == "__main__":
    main()
