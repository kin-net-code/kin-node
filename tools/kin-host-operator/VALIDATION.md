# Recovery validation scope

This increment adds forced execution, terminal-history archival and typed
operational errors. Unlimited default retention removes the observed lifetime
cap of 128 receipts. Implementation and local checks do not establish live
Pioneer recovery or acceptance by ChatGPT's current tool catalogue.

The combined local recovery suite passed **65 tests**: 27 core, 15 stdio/API,
14 installer and 9 bridge/transport checks. The run completed in 5.878 seconds.
The earlier capacity-only increment's 31-test count is historical. These local
results establish the tested implementation behavior; the live acceptance
steps below remain separate.

## Local core and API checks

Tests use private temporary directories, synthetic request IDs and harmless
shell commands. Existing checks cover actual execution/exit status, bounded
output, cancellation, timeout, principal checks, exclusive ledger ownership,
restart deduplication and failure to persist a terminal receipt.

The capacity regression runs 130 commands, retains every receipt, restarts on
the same SQLite database and retries the earliest/latest UUIDs without extra
side effects. An explicit finite ceiling and reopening with unlimited retention
are tested separately. No history deletion is required to remove the old cap.

The recovery acceptance cases are:

| Boundary | Required evidence |
| --- | --- |
| Forced admission | A fresh forced UUID runs at a finite ceiling; invalid/conflicting requests cannot preempt work. |
| Active preemption | The old tracked worker finishes cleanup before replacement execution; incomplete cleanup leaves the replacement unlaunched. |
| Retry during newer work | An earlier UUID returns its receipt without cancelling unrelated current work. |
| Admission concurrency | Forced and normal submissions cannot overlap execution or slip into the cancel/join interval. |
| Unknown outcomes | Normal admission blocks; explicit force acknowledges uncertainty without changing the old outcome or retry identity. |
| Clear | Terminal and acknowledged-unknown rows move atomically; running and unacknowledged unknowns stay retained. Nothing is cancelled. |
| Archive durability | Readback and UUID deduplication survive clear and restart; conflicting reuse still fails. |
| Storage failure | Copy/audit/delete roll back together; force cannot bypass a failed ledger. |
| Shutdown race | A force caller rechecks closure after waiting and cannot start against a closed operator. |
| Protocol | Five tools are listed; force is boolean; clear accepts an empty object; typed operational codes survive the adapter. |

Unknown historical rows contain no durable process identity. Acknowledging such
a row tests admission/audit behavior, not orphan termination. Process-group
cancellation also does not undo external effects.

## Installer and transport checks

The generated installer must match the adjacent reviewed source. Installer
checks cover accepted fingerprints, backup, preservation of original jobs
columns/receipts and rollback without overwriting newer ledger data. Installation
refuses running receipts, but preserves unknown outcomes unchanged so the new
API can be installed to reconcile them explicitly. Installation does not
acknowledge unknown jobs.

If a newer core has already archived jobs, rollback transactionally returns those
rows to the retained table before restoring an older core. A conflict must stop
rollback rather than lose retry identity. Payload identity is checked separately
so stale embedded source cannot be mistaken for the tested implementation.

The bridge/gateway must advertise the current backend schema, forward force and
clear, and preserve typed errors. Recognized transport updates and an existing
gateway reload are distinct from core installation. A local core test or an
installer file does not establish exposed MCP capability. Optional transport
mismatch must be reported separately from a successful core recovery.

## Live acceptance remains separate

The live route must expose the new schema/status fields, execute a fresh bounded
marker, allow independent receipt readback and suppress its repeated UUID.
Then verify forced tracked-job cancellation/replacement and history clearing
with archived readback. Record effective OS identity and installed revision.
Staging, service readiness, local tests and a metadata refresh alone are not
proof of restored host execution or running neural/LLM work.

This remains a prototype increment. The earlier canonical release gate reported
an explicit unmet remote-data review requirement; the existing
[source-level review](REMOTE-DATA-REVIEW.md) records that boundary. This work does
not relabel remote data as local-only, weaken that gate or claim a production
release audit. Host-specific routing and data custody remain live observations.
