# Changelog

## 1.0.0 (2026-12-02)

Added one section, "Simulator-Backed and Stateful Operations", before Red-Green-Refactor:
a boundary-case table for operations confirmed later (unverified confirmation, partial
failure, repeat before/after confirmation, untrusted input, failing cleanup, process
boundary, same-step override), a rule to prove each boundary test fails for the right
reason (including removing the fix path once when fix and test were written together),
and a rule to trace findings to tests and state what fakes cannot show. All upstream text,
the invocation metadata and `writing-good-tests.md` are unchanged.
