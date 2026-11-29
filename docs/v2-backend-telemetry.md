# V2 vehicle telemetry projection

This additive C6 response projection uses the same trusted V2 Ditto snapshot
for individual state, fleet entries and the fleet materializer. The existing
health, LiDAR, recovery, availability, identity and timestamp fields keep
their semantics. No producer or Ditto schema changes are required.

| API field | Source and handling |
|---|---|
| `telemetry.speedKmh` | C2 optional `velocityMetersPerSecond` (exact x/y/z in m/s) from the CARLA extractor or explicitly synthetic input. The adapter publishes the original companion after KUKSA writes, the V2 producer carries the vector in health, and C5 stores it in V2 Thing properties. Compute 3.6 × the 3D norm and enforce the existing VSS float range. Missing, malformed or out-of-range motion produces null. |
| `lidar.distanceMeters`, `lidar.sensorAvailable` | Existing C2 extractor or synthetic observation, carried in V2 health and persisted by C5. Preserve distance in metres and explicit sensor validity, including null distance for unavailable sensors. |
| `telemetry.batteryPercent` | Existing VSS traction-battery state of charge (%) has no V2 C5 persistence binding. Null. |
| `telemetry.coolantTemperatureCelsius` | Existing VSS engine coolant temperature (°C) has no V2 C5 persistence binding. Null. |
| `telemetry.coolantPressureKpa` | Project VSS engine coolant pressure overlay (kPa) has no V2 C5 persistence binding. Null. |
| `telemetry.frontLeftTirePressureKpa` | Existing VSS front-left tire pressure (whole kPa) has no V2 C5 persistence binding. Null. |

`telemetry.provenance` mirrors the value field names and includes `lidar`.
A trusted C5 observation's explicit `CARLA` or `SYNTHETIC` declaration applies
to its LiDAR and valid motion. A missing or suppressed speed and the four
unsupported signals report `UNKNOWN`. Missing or rejected snapshots also
report `UNKNOWN` for LiDAR. A trusted LiDAR observation with an unavailable
sensor retains its origin and reports invalidity through `sensorAvailable`.

Telemetry shares the original top-level `sourceTimestamp`. Stale snapshots
retain last-known speed with `availability=STALE`. After the existing
unavailable threshold, speed becomes null while the existing last-known
LiDAR, health and identity remain visible. Untrusted snapshots keep the
existing unavailable shape with null values. Telemetry never refreshes source
time, changes health classification, or affects fleet counts.

## Owner handoff

Ankit and Bayan must agree a versioned observation/companion and C5
persistence binding before any additional signal is exposed. It must carry
the numeric value, canonical unit, signal validity, source UTC and explicit
per-signal provenance. Record whether each signal shares the C2 observation
clock or has independent freshness. Keep coolant pressure's project-specific
VSS mapping and front-left tire pressure's whole-kPa representation explicit.
Ankit owns adapter validation and unit mapping, Bayan owns health-envelope
and Ditto persistence, and Emmanuel reviews any new CARLA evidence/source
mapping. The backend does not join legacy Thing values or KUKSA polling
samples to a C5 event. Affected-owner review is pending.

The [synthetic API examples](../tests/fixtures/v2/telemetry/vehicle-state-responses.json)
cover available CARLA and synthetic motion, LiDAR-only, stale, and unavailable
states. Each example is an individual state response and can also be used as
a fleet vehicle entry.
