# C5 status-readback evidence

The [status-readback schema](status-readback.schema.json) versions the
normalized sidecar independently of the analytics summary. Its root binds
the records to the capture run ID, provenance scope, capture implementation
revision and normalized capture SHA-256. A recorded capture requires the
capture implementation revision. The existing run metadata separately
records the analytics pipeline revision, capture SHA-256 and evidence file
references with SHA-256 checksums. Retain sanitized original Ditto responses
and producer/capture evidence alongside the normalized files.

## Matching a scoped status write

Use the genuine whole-Thing identity and v2 properties from the authorized
Ditto response. Read the active vehicle/session/generation and the matching
revision slot in _ingress.statusRecords. A status record contains idHash,
the lowercase SHA-256 of the original UTF-8 statusEventId, and fingerprint,
the lowercase SHA-256 of the domain-scoped C5 canonical status envelope.
Copy the complete observationRef from that original status envelope.
A current twin may point to a newer observation. Keep its latest reference
separate from the historical record. The watermark alone proves no
specific status match.

The validator checks raw sidecar and capture bytes against their expected
checksums and requires the sidecar run metadata to match the manifest.
It checks the authorized vehicle/session/generation, integer token types,
full original reference including exact wire sourceTimestamp, revision,
ID hash and fingerprint. Exact retries of the same captured status can
support one match. Ambiguous captured revisions or repeated readback
IDs or revisions fail validation. Matching requires a timed observation
within the half-open capture window. The capture end must be at or before
evidenceCutoff, and readbackAt must be at or after observedAt and strictly
before evidenceCutoff. A later readback is therefore possible after the
capture closes. The capture owner must establish comparable observer
clocks and capture/readback provenance. Readback time does not represent
commit or source time. A matching checksum establishes integrity only.

## Confirmed recovery boundary

A defensible duration needs a supported fault onset and completion on
original source UTC, and complete ordered persisted health and status
history through the episode in an authorized continuity scope. Prove
health writes for all required records, not just onset and completion.
Receipts corroborate specific health writes or reconciled exact retries.
They provide no status outcome or history completeness attestation.
Establish source and producer receipt continuity for the recovery window,
and resolve every relevant reset, conflict, missing record, and write
outcome through the documented cutoff. Do not infer continuity across a
session change, absence of a reset from a partial stream, or a commit from
a transport ACK. An unresolved or ambiguous history leaves
confirmedDurationSeconds null. Preserve observedDurationSeconds
independently, and require separate verified clear execution evidence for
clearToRecoverySeconds.

The validator returns only matching records from a supplied sidecar.
An empty list supplies no confirmation. Its matches are not a history
completeness decision. The current Beam run and summary do not ingest
readback as a complete-history source or promote a duration. Incomplete
evidence does not block delivery of the analytics PR.

See the [C5 interface contracts](../../../docs/v2-interface-contracts.md)
and [acceptance runbook](../../../docs/v2-c5-acceptance.md).
