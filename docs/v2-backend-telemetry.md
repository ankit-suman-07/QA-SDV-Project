# V2 vehicle telemetry projection

This additive C6 response projection uses the same trusted V2 Ditto snapshot
for individual state, fleet entries and the fleet materializer. The existing
health, LiDAR, recovery, availability, identity and timestamp fields keep
their semantics.

| API field | Source and handling |
|---|---|
| `telemetry.speedKmh` | C2 optional `velocityMetersPerSecond` (exact x/y/z in m/s) from the CARLA extractor or explicitly synthetic input. The adapter publishes the original companion after KUKSA writes, the V2 producer carries the vector in health, and C5 stores it in V2 Thing properties. Compute 3.6 × the 3D norm and enforce the existing VSS float range. Missing, malformed or out-of-range motion produces null. |
| `lidar.distanceMeters`, `lidar.sensorAvailable` | Existing C2 extractor or synthetic observation, carried in V2 health and persisted by C5. Preserve distance in metres and explicit sensor validity, including null distance for unavailable sensors. |
| `telemetry.batteryPercent` | Supporting battery state of charge (%) or null. |
| `telemetry.coolantTemperatureCelsius` | Supporting engine coolant temperature (°C) or null. |
| `telemetry.coolantPressureKpa` | Supporting coolant pressure from the project overlay (kPa) or null. |
| `telemetry.frontLeftTirePressureKpa` | Supporting front-left tire pressure (whole kPa) or null. |

`telemetry.provenance` mirrors the value field names and includes `lidar`.
A trusted C5 observation's explicit `CARLA` or `SYNTHETIC` declaration applies
to its LiDAR and valid motion. Missing, invalid or suppressed signals report `UNKNOWN`. Missing or rejected snapshots also
report `UNKNOWN` for LiDAR. A trusted LiDAR observation with an unavailable
sensor retains its origin and reports invalidity through `sensorAvailable`.

Telemetry shares the original top-level `sourceTimestamp`. Stale snapshots
retain last-known telemetry with `availability=STALE`. After the existing
unavailable threshold, the telemetry values become null while the existing last-known
LiDAR, health and identity remain visible. Untrusted snapshots keep the
existing unavailable shape with null values. Telemetry never refreshes source
time, changes health classification, or affects fleet counts.

## Supporting telemetry 1.0.0

The C2 companion and C5 health envelope may carry `supportingTelemetry`
with an independent `schemaVersion: "1.0.0"` and exactly these four API-name
keys. Each reading has exactly `value` and `provenance`. A valid number
uses `SYNTHETIC`. Missing or invalid source values use `null` and `UNKNOWN`.
Validity follows the value's presence. All readings share the enclosing
observation's original `sourceTimestamp`. Absent optional blocks remain
valid on existing 2.0.0 envelopes.

| Key | VSS path | Type and unit |
|---|---|---|
| batteryPercent | `Vehicle.Powertrain.TractionBattery.StateOfCharge.Current` | float percent, 0–100 |
| coolantTemperatureCelsius | `Vehicle.Powertrain.CombustionEngine.EngineCoolant.Temperature` | finite VSS float, Celsius |
| coolantPressureKpa | `Vehicle.Powertrain.CombustionEngine.EngineCoolant.Pressure` | finite nonnegative VSS float, kPa (project overlay) |
| frontLeftTirePressureKpa | `Vehicle.Chassis.Axle.Row1.Wheel.Left.Tire.Pressure` | uint16, whole kPa |

The adapter generates deterministic readings from vehicle identity and frame.
It writes valid values to the mapped broker with the observation time and
publishes the enriched companion only after confirmation. Null signals are
omitted from broker writes. Consumers use the companion snapshot and never
join an older VSS value. Velocitas carries these fields through health
classification. C5 rejects noncanonical blocks before persistence, includes
the full block in the canonical fingerprint and commits it with the observation.
A same-ID change is a conflict. Status updates and the pending rollover fence
retain the accepted supporting telemetry. A successor replaces it with its
own observation. Existing persistence receipt and session rules apply.

For rollout, update the C5 producer and ingress readers before starting an
enriching publisher. Supply the checked-in
[`vss-with-autonomous-sensors.json`](../vehicle-simulator/config/vss-with-autonomous-sensors.json)
to each mapped KUKSA broker. It includes the project coolant-pressure overlay.
The publisher fails closed if the broker does not confirm the required types,
units and writes. Existing pending publisher records keep their original wire
bytes through an upgrade.

[Per-vehicle supporting examples](../tests/fixtures/v2/telemetry/supporting-telemetry.json)
use synthetic inputs. Affected-owner review remains pending.

The [synthetic API examples](../tests/fixtures/v2/telemetry/vehicle-state-responses.json)
cover available CARLA and synthetic motion, LiDAR-only, stale, and unavailable
states. Each example is an individual state response and can also be used as
a fleet vehicle entry.
