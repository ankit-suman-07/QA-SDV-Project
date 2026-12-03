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
