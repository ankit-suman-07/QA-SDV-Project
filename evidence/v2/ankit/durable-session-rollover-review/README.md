# PR #88 rollover review follow-up

2026-12-02. Started from PR head `514dd2e22301bac6fc3368f72b30b0b406eb624f`. The test and implementation changes verified below are the versions in the two review-fix commits on this branch, ending at the commit containing this record.

Python 3.12.16 with the local Ditto HTTP substitute and shared authorization fixture:

```sh
python -B -m pytest -p no:cacheprovider -q tests/test_c5_ditto_store.py tests/test_c5_replay_ledger.py tests/test_v2_ditto_writer.py --tb=short
git diff --check
```

Exit 0 for both checks. Pytest reported 111 passes. The four initial targeted cases reproduced rejection of an already-activated claim reply and invocation of a durable claim before capacity validation. The green checks cover a competing activation with a matching fence, rejection with a missing fence, metadata and readback limits with no claim or PUT, and revalidation after a 412 and a larger predecessor observation. The latter preserves the existing claim and predecessor projection and performs no confirmation.

The original [synthetic CI job](https://github.com/ankit-suman-07/QA-SDV-Project/actions/runs/46937263320/job/143662034210) stopped on a GHCR manifest request for KUKSA 0.7.0 with EOF. The original [V1 readiness artifact](https://github.com/ankit-suman-07/QA-SDV-Project/actions/runs/46937263341/artifacts/15637314110) records `edge up -d --build` exit 1 in command 005 after `kuksa-002` hit GHCR EOF. The harness stopped before launching ingress or running the V1 behavioral gates. Both failures were registry access failures.

Used the repository V2 systematic debugging workflow to trace the failure points and the Ankit verification-before-completion customization to check the observed results. The authorization and persistence tests use substitutes. Live backend and Ditto rollover, producer cutover, joined three-vehicle acceptance and endurance remain pending.
