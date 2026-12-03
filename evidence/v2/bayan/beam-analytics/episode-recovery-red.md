# Fault episodes and recovery RED

November 30, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. The production pipeline retained
SHA-256 4ed6b0a4fd93fa5e962a374a9dfdd56d6ef01ada600b02c05e6df8f128dc9860.

The existing episode-boundaries fixture expects two observed onsets for
vehicle-002 in session-1 generation 1. The first has one completed
recovery, from source UTC 00:00:00.250Z to 00:00:02.350Z on January 1,
2026. The duration is 2.100 seconds. Recovery progress starts at
00:00:00.350Z, so the continuous recovery window is 2.000 seconds.
The second onset at 00:00:03.000Z is right-censored despite a stale
delivery carrying an older source time.

The new interrupted-and-censored fixture has two known obstruction
onsets on different vehicles and a sensor failure active at both edges
of the window. A source-silence status resets vehicle-002 recovery
while retaining its active fault. Neither it nor the other active
faults yields a completion. The sensor failure is both-censored and
the two obstructions are right-censored. All unavailable endpoints and
durations remain null. This fixture uses authorized generation 1 scopes
and supplies no rollover evidence.

A test-derived variant omits the 00:00:00.750Z health row, leaving a
0.900-second gap during recovery. The earlier episode has a known
onset and GAP state with unknown completion and duration. The later
healthy classification remains authoritative. No fixture includes
receipt-confirmed episode or clear-execution timing. The synthetic
observer timestamps can exercise capture continuity, while real
producer-clock continuity needs independent evidence.

Used the pinned non-networked SDK Docker prefix in
[checkpoint-2-baseline.md](checkpoint-2-baseline.md), with
/work/velocitas-app/app/src appended to PYTHONPATH:

- `docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py -k BeamEpisodeContractTest --tb=short`
  exited 1 with five failures and five deselections. All five completed
  DirectRunner and passed capture validation. They failed on missing
  episode records. The status reset projection assertions passed before
  the interrupted-episode assertion failed.
- `docker run @beamDocker -m pytest -p no:cacheprovider -q tests/test_v2_beam_analytics.py tests/test_c5_fingerprint.py tests/test_c5_replay_ledger.py tests/test_c5_ditto_store.py velocitas-app/app/tests/test_v2_receipt_gate.py -k 'not BeamEpisodeContractTest' --tb=short`
  exited 0 with 196 passes and five deselections. The prior baseline,
  receipt and status regressions ran on DirectRunner.

No production code or approved schema was changed.
