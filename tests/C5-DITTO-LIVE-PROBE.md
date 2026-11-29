# Isolated C5 Ditto probe

## Reproduction prerequisites

The repository-side files provide a test-only request transport and its
offline tests. The verified live run used an unpublished isolated Ditto
3.9.3 Compose configuration, an external executable probe runner,
run-scoped authentication setup, and external policy and capacity regression
suites. The repository files alone are insufficient to reproduce the complete
live run. Authorized reviewers need access to the verified external artifacts
or an equivalent independently validated setup.

1. Confirm Docker Engine connectivity with `docker version` and
   `docker context show`. Identify an independently provisioned loopback
   gateway with an explicit port and test-only credentials. Confirm the
   actual Things service is Ditto 3.9.3 from its runtime versions or
   image digests. Stop if the engine, isolated instance, or test
   credentials are unavailable. Leave existing containers untouched.
2. Generate a run ID with `uuid.uuid4().hex`. Create a run-specific
   policy and exactly one Thing named `sdv:c5-live-probe-<run-id>`
   using create-only preconditions. Abort if either name is occupied.
   Grant the probe principal access only to its disposable resource.
   Verify the Thing identity, policy, and `attributes.vehicleId` on
   readback. Start with no V2 feature. Record the resource identifiers
   created by this run for cleanup.
3. Set `PYTHONPATH` to the Task 3 worktree and its `tests` directory.
   Instantiate `ProbeThingTransport` from `c5_probe_transport.py` with
   the isolated gateway URL, the fixture's allowed application vehicle,
   the run ID, and a `requests.Session` request callable. The verified run
   set `session.trust_env = False` to disable proxy environment inheritance
   and passed `allow_redirects=False` on HTTP requests. Pass the transport as
   the explicit `request` argument to `C5HealthStore`. Supply the same
   gateway via `DittoConfig` and an explicit test-only initial session.
   The helper routes only the adapter's approved health read and write URLs.
4. Send a valid health observation to `persist_health`. Read back the
   physical Thing and V2 properties directly. Verify the feature-level
   create-only PUT, projection, original identity and digest, replay
   state, and actual response and ETag. Record only sanitized evidence.
5. Use two independent adapter instances and request transports. Hold
   one client's conditional properties PUT after its GET. Commit the
   other client's update, release the first PUT, and capture Ditto's
   HTTP 412. Verify the stale client reloads the ETag and rejects
   conflicting reuse. Compare persisted history before and after.
6. Create a fresh adapter and transport for the same run. Verify exact
   retry reconciliation, changed-content rejection, historical ID reuse
   rejection, and the original persisted digest. Use low test budgets
   to check acceptance at the limit and rejection before a write.
   Record uncertain-write recovery only if the test safely exercises
   and observes it.
7. Confirm the resource identities and ownership, then remove only the
   Thing and policy created by this run. Keep existing project twins and
   services untouched. Offline mapping tests do not require Docker and
   do not establish live Ditto behavior.

## Verification results

| Scope | Result |
| --- | --- |
| Standalone live Ditto C5 verification | **PASS** |
| Real MQTT-to-Ditto integration | **NOT VERIFIED** by this probe |
| Full V2 end-to-end acceptance | **PENDING** |

- Confirmed Eclipse Ditto 3.9.3 in an authenticated, isolated deployment
  exposed only on `127.0.0.1:18080`, with a dedicated Docker network and
  MongoDB volumes. Strict policy ownership passed with `importable: never`.
- The disposable Thing started without a V2 feature. Two accepted observations
  persisted with the expected health projection, fingerprints, replay ledger,
  and original application vehicle identity.
- A conditional update returned HTTP 204. A stale conditional update returned
  HTTP 412. The adapter reloaded the winning state and rejected the conflicting
  event. A fresh adapter reconciled the exact retry and rejected both
  changed-content reuse and historical event-ID reuse.
- The third observation raised `WatermarkError("C5_REPLAY_CAPACITY")` at the
  test limit of two observations. No additional HTTP PUT occurred, and the
  final authenticated readback matched the full pre-rejection properties,
  including the projection and replay ledger.
- Ownership-guarded deletion of the Thing and policy returned HTTP 204,
  followed by HTTP 404 readbacks. Isolated Docker teardown succeeded. The 11
  original containers, five networks, and 11 volumes matched the baseline
  after normalizing mount order.
- Offline preflight passed all 41 tests (15 policy, 11 capacity, 15 transport).

### Evidence and run history

The external evidence archive is `Bayan-Phase-V2-Evidence/c5-ditto-live-probe-prep-v1/`.
Each run directory contains its own `SHA256SUMS.txt`. All 70 listed file
checksums verified, including 17 for the passing run.

| Run directory | Outcome |
| --- | --- |
| `run-a7620f763b9d436a90f32800e905499f` | Failed strict policy ownership verification before Thing creation. |
| `run-8ac8d52c567442408b22cc1ff057f844` | Diagnostic rerun isolated the unexpected `importable` field in the policy readback. |
| `run-6588362aa9d948beb2f21918ecaeb14c` | Passed policy, persistence, HTTP 412, and fresh-adapter checks. The external runner failed at the capacity assertion. |
| `run-243d46be83e14851b712da45d424325b` | Passed all standalone live checks, including capacity rejection and final readback. |
