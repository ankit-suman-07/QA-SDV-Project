# V2 backend telemetry evidence

Baseline `5a3ae48ffff43981b16632af055d4dff5ab846b7`.
Implementation `d0897a43a5f59eca7614a080e22229102fe96e63`.
See the [field mapping and owner handoff](../../../../docs/v2-backend-telemetry.md)
and [synthetic dashboard API examples](../../../../tests/fixtures/v2/telemetry/vehicle-state-responses.json).

## Verification

Backend commands ran in `backend/` using the existing local Java 21 JDK and
Maven's offline cache. Tests used synthetic fixtures and an isolated HTTP
substitute for Ditto.

| Command | Expected and observed result |
|---|---|
| `bash mvnw -o -q '-Dtest=V2FleetProjectionTest#telemetryMatchesIndividualFleetAndMaterializedStateWithoutCrossVehicleFallback' test` | Expected red before implementation. Exit 1, 1 failure. Speed 18 km/h expected, absent JSON property read as 0. |
| `bash mvnw -o -q -Dtest=V2FleetProjectionTest test` | Exit 0, 24 tests. Speed and provenance map independently for all three vehicles. Malformed motion keeps trusted health. Stale and unavailable states preserve the existing observation semantics. Individual, fleet API and materialized entries match. |
| `bash mvnw -o -q test` | Exit 0, 246 tests, zero failures, errors or skips. Includes the final response fixture comparisons and existing V1 and V2 behavior. |
| `python -B -m scripts.v2_dev.check` | Exit 0, 29 synthetic JSON fixtures and 8 preparation tests. |
| `git diff --check` | Exit 0. |

The test-first pass exercised the existing wire contract before implementing
the projection. The repository verification workflow kept component evidence
separate from live acceptance.

## Boundaries

Validated sources are persisted C5 motion and LiDAR, using the original
observation timestamp and provenance. Legacy speed and battery field names
are ignored even if present. The C5 envelope has no battery, coolant or tire
bindings, so those stay explicitly null with unknown provenance. The existing
strict whole-Thing JSON validation also continues to reject untrusted snapshots.
The frontend and producer schemas were outside this change. The affected owners
must review any future supporting-signal contract, and live producer-to-Ditto
telemetry remains to be verified.
