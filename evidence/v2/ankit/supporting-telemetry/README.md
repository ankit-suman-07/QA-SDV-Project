# V2 supporting vehicle telemetry verification

December 3, 2026. Baseline `1c805c7b536ec3357c0325ec71d8a32dec6d6ea6`
includes #75 backend telemetry, #84 Vehicles, and #88 durable rollover.
The verification commit containing this record is the tested content.
Independent of #91.

| Boundary | Expected and observed |
|---|---|
| C2 adapter and companion | Distinct deterministic readings for vehicle-001 through 003. KUKSA calls carry the observation UTC, original core fields survive enrichment, and the first enriched wire is durable during retries. The migration test resumes pre-extension pending bytes. |
| C5 | Real producer, fingerprint, replay and store code through substitute transport. Tests confirm strict optional-block handling, one accepted write per exact retry, same-ID changes rejected, matching health receipt, untouched peers, and predecessor telemetry retained until successor health commits. |
| C6 and dashboard | Spring holds the four supporting values and signal provenance in the shared projection. Individual, fleet and materialized fixture responses agree. Invalid and missing fields become null with UNKNOWN provenance. Stale readings retain their timestamp; unavailable telemetry is suppressed. The existing Vehicles cards show values, units and Synthetic provenance. |
| Beam | DirectRunner processes extended synthetic health rows with identical summary accounting, apart from the capture hash. The Beam pipeline is unchanged. |

## Commands and results

Python 3.12.16, KUKSA SDK 0.5.1, Beam 2.78.0, JDK 21, and Chrome with
Playwright Core. Commands run from the repository root unless indicated.

```sh
PYTHONPATH=velocitas-app/app/src python -B -m pytest -q -p no:cacheprovider \
  tests/test_v2_supporting_telemetry.py tests/test_v2_observation_publisher.py \
  tests/test_v2_observation_mapping.py tests/test_c5_fingerprint.py \
  tests/test_c5_ditto_store.py tests/test_c5_replay_ledger.py \
  tests/test_v2_producer_outbox.py --tb=short
(cd backend && bash mvnw -B -o -Dtest=V2FleetProjectionTest test)
PLAYWRIGHT_MODULE=/tmp/qa-beam-dashboard-browser/node_modules/playwright-core/index.mjs node frontend/tests/vehicles-browser.mjs
git diff --check
```

- Python exited 0 with **214 passed and 19 passing subtests**. The KUKSA SDK
  test uses a stub for the gRPC endpoint. The Beam check ran the actual local
  DirectRunner on synthetic input.
- Spring exited 0 with **25 passed** using a loopback Ditto substitute.
  The sandbox initially denied the loopback bind. The scoped retry enabled it.
- Chrome exited 0 using intercepted HTTP responses. It covered the four
  synthetic metrics, unavailable values, vehicle switching, responsive layout
  and the existing V1 view.
- The focused regressions exposed a Beam schema reference error and validation
  at the wrong ingress entry point during development. The final schema keeps
  existing references and the validator runs at the V2 health boundary.
- Used the project's customized verification-before-completion workflow to map
  requirements to observable evidence and retain the component boundaries.

No CARLA, production brokers, or real Ditto runtime were started. Joined
three-vehicle acceptance, live broker metadata and write confirmation, and
live rollover remain pending. The [contract](../../../../docs/v2-backend-telemetry.md)
records the deployment order and required VSS overlay. Affected-owner review
remains pending.

## CI review follow-up — December 3, 2026

At `1f138dedbf73c2b5962e0230c72d2087d51b301f`, the
[Python CI job](https://github.com/ankit-suman-07/QA-SDV-Project/actions/runs/47151992042/job/144415663527)
reported one failure. The CARLA sub-millisecond-anchor regression still
expected the original input JSONL bytes on MQTT. The publisher now emits a
durable enriched companion. Reproduced the failing assertion locally, then
updated the test to compare the entire decoded original envelope after
removing the new block, and assert the provenance, MQTT route and KUKSA source
time. The original wire is still the source retry identity. The existing
publisher test separately asserts that MQTT retries reuse identical
enriched bytes.

Added `carla-bridge/tests/test_carla_observation.py` to the focused Python
selection above and reran on the fix content in the commit containing this
record. Python exited 0 with **228 passed and 19 passing subtests**.
`git diff --check` exited 0. The earlier Spring and browser results apply to
unchanged backend and frontend code. Used the customized systematic-debugging
and verification workflows to trace the first divergence and record the
original failed check alongside the corrected result.

Demo [PR #91](https://github.com/ankit-suman-07/QA-SDV-Project/pull/91) at
`4055f6ca5c073c1549cf8bda5a794448abd1731c` has no changed-file overlap.
Exported its `check_scenario_run.py` and `live-2026-12-03-frame-review`
artifacts with `git archive` into a temporary directory. Ran the checker
with PYTHONPATH pointing to the telemetry checkout and the scenario directory
as the only argument. For all three vehicles, publication was **799/799**
on obstruction-vehicle-002 and **449/449** on fault-vehicle-001.
Exit 0 for both. This is replay of captured CARLA data through the real
enriching publisher with stub brokers. It does not verify the joined runtime.

The review also found the same raw-envelope expectation in
`scripts/v2_acceptance/verify_trace.py`. An enriched three-vehicle trace
failed with “companion changed the source envelope” before the correction.
The checker now permits only the supporting block as an addition, verifies
the matching KUKSA write set, and checks supporting evidence through health,
Ditto and API. It rejects changed source fields, lost persistence fields and
an API value mismatch. Legacy trace fixtures still pass.

```sh
python -B -m pytest -q -p no:cacheprovider tests/test_v2_trace.py \
  carla-bridge/tests/test_carla_observation.py tests/test_v2_supporting_telemetry.py --tb=short
git diff --check
```

Both exited 0 on the content of this follow-up, with 31 passing tests and
four passing subtests. These are synthetic and component checks.
