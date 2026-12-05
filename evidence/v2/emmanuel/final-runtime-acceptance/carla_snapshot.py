"""Save one RGB frame per demo vehicle from the running CARLA world (read-only for the scenario).

Run inside the qa-sdv-carla-client:0.9.15 image. For each vehicle whose role_name is
vehicle-00N it spawns a temporary chase camera above and behind the car, waits for one
frame, saves it, and destroys the camera. It also saves one overhead frame that shows all
three cars when they are close enough, and writes the actor list (id, role, location,
speed) to actors.json. Nothing else in the world is changed; the fleet runner keeps
ticking the world (synchronous mode), so frames arrive on its ticks.
Usage: python3 carla_snapshot.py OUT_DIR [HOST]
"""
import json, math, os, queue, sys
import carla

out = sys.argv[1]; host = sys.argv[2] if len(sys.argv) > 2 else "host.docker.internal"
os.makedirs(out, exist_ok=True)
client = carla.Client(host, 2000); client.set_timeout(60)
world = client.get_world()
cars = {a.attributes.get("role_name"): a for a in world.get_actors().filter("vehicle.*")
        if a.attributes.get("role_name", "").startswith("vehicle-00")}
bp = world.get_blueprint_library().find("sensor.camera.rgb")
bp.set_attribute("image_size_x", "1280"); bp.set_attribute("image_size_y", "720"); bp.set_attribute("fov", "90")


def shoot(name, transform, parent=None):
    cam = world.spawn_actor(bp, transform, attach_to=parent) if parent else world.spawn_actor(bp, transform)
    q = queue.Queue(); cam.listen(q.put)
    try:
        for _ in range(3):  # skip the first frames while the camera settles
            img = q.get(timeout=60)
        img.save_to_disk(os.path.join(out, name))
    finally:
        cam.stop(); cam.destroy()


actors = []
for role, car in sorted(cars.items()):
    loc, v = car.get_location(), car.get_velocity()
    actors.append({"role": role, "id": car.id, "type": car.type_id, "x": round(loc.x, 1), "y": round(loc.y, 1),
                   "speedMps": round(math.sqrt(v.x ** 2 + v.y ** 2 + v.z ** 2), 2)})
    shoot(f"carla-{role}-chase.png", carla.Transform(carla.Location(x=-8, z=4), carla.Rotation(pitch=-15)), car)
if cars:
    xs = [c.get_location().x for c in cars.values()]; ys = [c.get_location().y for c in cars.values()]
    span = max(max(xs) - min(xs), max(ys) - min(ys), 30)
    centre = carla.Location(x=sum(xs) / len(xs), y=sum(ys) / len(ys), z=span * 0.75 + 20)
    shoot("carla-fleet-overhead.png", carla.Transform(centre, carla.Rotation(pitch=-90)))
json.dump({"map": world.get_map().name, "vehicles": actors}, open(os.path.join(out, "actors.json"), "w"), indent=2)
print(json.dumps(actors))
