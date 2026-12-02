# Beam analytics details contract

Version 1.0.0 describes a distinct analytics-details.json artifact.
The current summary.json, summary.csv and run-metadata.json retain their
approved formats. The CLI writes this companion alongside those exports.

The companion carries schemaVersion, runId, scope, implementationSha,
captureSha256 and analyticsPipelineRevision. Those values must match the
summary and run metadata from the same run. A capture checksum identifies
input bytes and carries no persistence or completeness assertion. Emit
UTF-8 JSON with sorted keys, two-space indentation and a final LF.

## Input accounting

Count one physical JSONL line per delivery, including blank and malformed
lines. A terminal newline does not create an extra line. Count a final
unterminated line if it contains bytes. An empty file contributes zero.

Every physical line contributes to exactly one of these categories:

| Category | Meaning |
|---|---|
| eligibleByBoundary | A retained unique delivery that passes the applicable rules for health, status or healthReceipt. Health delivery eligibility matches observed health counts even if source ordering later excludes that delivery from episode replay. A valid unmatched receipt is eligible as a delivery and contributes no confirmation. |
| exactDuplicatesByBoundary | Additional copies of an exact health fingerprint or eligible status retry. A receipt retry uses its full validated vehicle, session, generation and observation reference. Exact receipts do not increase either eligible or confirmed counts. |
| parserRejectedRows | Invalid JSON/UTF-8, blank lines, duplicate object keys or parser limits. Use MALFORMED_JSON for blank and malformed syntax. Keep a distinct reason for duplicate keys if detected. |
| semanticRejectedRows | Well-formed lines rejected for schema, identity, routing, clock or status-history rules, and numeric token validation failures. Retain the C5 reason where available. Use UNAUTHORIZED_SESSION for manifest scope rejection, OUT_OF_ORDER for stale status and REFERENCE_MISMATCH for a mismatched accepted status reference. |
| conflictingRows | For a conflicting health identity, count all deliveries of that identity here. For a status conflict, count the rejected delivery, preserving any earlier eligible status. Use EVENT_ID_CONFLICT and do not count those same rows as duplicates, eligible or semantic rejects. |

capturedRows equals the sum of these disjoint categories. Counts by boundary
describe observed qualifying lines in the file. A boundary absent from the
capture has zero counted lines, while the approved summary evidence flags
still distinguish unavailable channels from captured channels. Group all
rejected rows by their terminal rejection reason exactly once. The approved
summary validation total equals semanticRejectedRows plus conflictingRows.
ingressRejectedDeliveries remains null without independent disposition
evidence and is excluded from captured-row arithmetic.

## Fleet recovery

Count knownObservedOnsets from recorded episodes with a supported onset.
Count eligibleCompletedSamples only for COMPLETED intervals with a verified
observed duration and known endpoints. Sum duration in milliseconds and
divide that sum by the total eligible sample count across vehicles. Keep
precision through aggregation and serialize numeric values without fixed
decimal-place rounding. Do not average vehicle means. Time comes from original source UTC. A captured
status, transport ACK, receipt or checksum cannot manufacture a duration
sample. This companion publishes observed aggregates only.

Count excludedIntervals and classify each excluded episode once, using
its LEFT_CENSORED, RIGHT_CENSORED, BOTH_CENSORED, or GAP state. Use
DURATION_UNAVAILABLE for an otherwise completed interval without a usable
duration. An available empty episode list has zero onsets and exclusions.
If episode accounting is unavailable, those two totals are null and no
exclusions are claimed. With no eligible duration samples, count and sum
are zero and the mean is null. The original summary and CSV remain the
source of episode-level and persistence-qualified fields.
