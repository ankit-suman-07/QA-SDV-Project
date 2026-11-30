# Per-vehicle session integration verification

Baseline `b0ae363` (merged #72). Producer reviewed at
`637c6ad20a410da9692b489406b134c343a14c23` (#76). Consumer implementation
`1ff9c7b`; regression checkpoint `77347a0` (same runtime code).

| Check | Observed result |
|---|---|
| Added consumer cases before implementation | Failed on missing top-level session fields and manifest identity validation. Exit 1. |
| `python -m pytest -q -p no:cacheprovider tests/test_v2_integration_environment.py tests/test_v2_observation_mapping.py tests/test_v2_observation_publisher.py carla-bridge/tests/test_run_manifest.py` | 47 passed, 31 subtests passed, exit 0. Python 3.12. |
| #76 `python -m pytest -q carla-bridge/tests/test_per_vehicle_sessions.py -k 'not scenarios'` | 18 passed, exit 0. CARLA-free. |
| #76 fresh-state negative probe | A directory with an existing legacy state accepted generation-1 per-vehicle claims. The runner currently performs this preflight after world setup and warmup. |
| #73 preparation CLI with an offline row-shaped manifest | Output was byte-identical to the staged, three-vehicle generation-1 input. Exit 0. The rehearsal reference carries no run approval. |

The owner-reported #76 run used local test identities. It reported 299/299/249
observations, a 5.1-second pause isolated to vehicle-003, and clean shutdown.
This verifies the recorded CARLA component boundary. Joined C5, actual
KUKSA/MQTT/Ditto endpoints, and run authorization remain deployment inputs.

The #76 scenario evidence checker currently injects a vehicle's session at the
manifest top level while retaining all three distinct rows. Once consumers
support the per-vehicle format, pass the original manifest to the publisher
when replaying that evidence. The consumer rejects conflicting top-level and
row sessions.

## PR #77 review follow-up

The regression against `c22839a7` reproduced publisher acceptance of duplicate
manifest keys. Both CLI entry points now reject duplicate `sessionId`,
`vehicleId`, and `vehicles` keys and conflicting shared and row identities
before creating a launcher manifest or publisher state. The runbooks require
approval before CARLA launch and comparison of the emitted manifest before
publication. Focused offline tests covered legacy shared sessions as well.

Run from the repository root with Python 3.12:

```sh
python -m pytest -q -p no:cacheprovider tests/test_v2_integration_environment.py tests/test_v2_observation_mapping.py tests/test_v2_observation_publisher.py carla-bridge/tests/test_run_manifest.py
git diff --check
```

48 tests and 39 subtests passed. Both commands exited 0.
