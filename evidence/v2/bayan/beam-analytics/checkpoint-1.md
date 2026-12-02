# Beam analytics Checkpoint 1

November 30, 2026. Base 52bebe38b626530223d74113e8bdc6735bb7a449,
branch bayan/feature/v2-beam-analytics, with the uncommitted Checkpoint 1
files listed by Git status. Checks used CPython 3.12.10 on Windows ARM64.

- `py -3.12-arm64 -B -m unittest tests.test_v2_beam_analytics -v` exited
  1. Both fixture checks passed. The acceptance test failed because
  Checkpoint 2 has yet to supply the named pipeline entry point.
- `py -3.12-arm64 -B -m pytest -p no:cacheprovider -q tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_v2_beam_analytics.py -k 'not test_three_vehicle_baseline_deduplicates_observed_health'`
  exited 0 with 133 passes and one deselection. The fixture checks used
  the existing C5 fingerprint, status reference and replay ledger logic.
- Python parsed all six JSON files. The one malformed JSONL line is an
  intentional parser test. Full Draft 2020-12 instance validation was
  unavailable in the checked interpreter.
- `git diff --check` and per-file `git diff --no-index --check` found no
  whitespace errors after removing an extra blank line. The fixture-local
  Git attribute preserves LF for exact capture hashes.
- Applied the repository TDD workflow by recording the failing acceptance
  test before pipeline implementation. Used Ankit's version 1.0.0
  verification guidance to check fixture behavior separately from the
  failing acceptance gate. This checkpoint did not evaluate skill variants.

The fixture outputs are synthetic expectations. No Beam or live CARLA run
was performed. No services were started. The proposed readback, disposition
and clear-execution sidecar formats and Ankit's consumer review remain open.
The next checkpoint starts with the failing baseline test.
