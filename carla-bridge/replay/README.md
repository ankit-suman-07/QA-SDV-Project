# CARLA scenario replay inputs

**Provenance: CARLA** (live recordings, not synthetic). Recorded 2026-11-28 UTC on
Town10HD_Opt, CARLA 0.9.15 (Windows build under Wine on macOS arm64), client 0.9.15
in the `linux/amd64` container, code `5e07080` on `emmanuel/feature/v2-carla-scenarios`,
autopilot (`DRIVE=1`, seed 7, spawn points 1,2,3), synchronous 0.1 s ticks.

These recordings use the original attached-prop obstruction (a prop 3 m ahead,
moving with the car). The road obstruction that replaced it (PR #81) is not
re-recorded here; see `evidence/v2/emmanuel/carla-scenarios/README.md`.

Each folder is one run, copied unchanged: `manifest.json`, `vehicle-00N.jsonl`
(V2-C2 observations, publisher input), `ground-truth.jsonl` (independent scenario
log) and `summary.json`.

| Folder | Command | Scenario (ground truth) |
|---|---|---|
| `obstruction-http-vehicle-002` | `CONTROL=1 DRIVE=1 DURATION_SECONDS=0 sh carla-bridge/run-fleet.sh`, then HTTP inject/clear twice | obstruction on vehicle-002, frames 8222–8323 and 8424–8525 |
| `obstruction-vehicle-002` | `SCENARIO=obstruction-vehicle-002.json DRIVE=1 DURATION_SECONDS=30 sh carla-bridge/run-fleet.sh` | obstruction on vehicle-002, 5–15 s |
| `dropout-vehicle-003` | `SCENARIO=dropout-vehicle-003.json …` | vehicle-003 silent 5–10 s |
| `degrade-vehicle-001` | `SCENARIO=degrade-vehicle-001.json …` | vehicle-001 unavailable 5–15 s |

Replay one vehicle into the publisher:

```bash
python -m scripts.v2_dev.observation_publisher --vehicle vehicle-002 \
  --manifest carla-bridge/replay/obstruction-vehicle-002/manifest.json --state-dir <dir> \
  < carla-bridge/replay/obstruction-vehicle-002/vehicle-002.jsonl
```

These keep their original session generations (4–7) and timestamps. A consumer
that has already seen a later generation will reject them as out of order: use a
fresh state directory. They are not under `tests/fixtures/v2/`, whose check
requires SYNTHETIC labels.
