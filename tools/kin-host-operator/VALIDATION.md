# Recovery validation scope

This increment adds forced execution, terminal-history archival and typed
operational errors. Unlimited default retention removes the observed lifetime
cap of 128 receipts. The reviewed repair was installed through the existing
owner-authorized route on 18 December 2026. Its recovery controls are exposed,
and the live functional API acceptance passed all 14 checks.

The combined local recovery suite passed **65 tests**: 27 core, 15 stdio/API,
14 installer and 9 bridge/transport checks. The run completed in 5.878 seconds.
The earlier capacity-only increment's 31-test count is historical. These local
results establish the tested implementation behavior; the live acceptance
record below is separate evidence.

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

## Recorded live acceptance — 18 December 2026

The functional source under review is
`04d9bcc4bf30cca861ad0e546a25d6854b9dcf4e`. After owner-authorized installation,
the saved live acceptance reported `status: passed` and all **14 checks true**:

| Boundary | Observed result |
| --- | --- |
| Availability and retention | The operator was available with unlimited retention; a historical receipt remained readable. |
| Execution and ownership | The seed command executed once, and active work remained owned before preemption. |
| Forced retries | A duplicate forced UUID returned its earlier receipt without preempting unrelated active work. |
| Tracked preemption | The tracked command was cancelled and cleaned up before replacement work completed. |
| Clear and readback | Clearing while idle archived completed history, preserved the historical receipt and kept archived output readable. |
| Retry identity | An archived UUID deduplicated, and a repeated clear found no remaining eligible history. |

These results accept the repair's command, preemption and history behavior.
Effective identity, installation details, request IDs and raw receipts remain
in the operator's protected evidence storage. The digests below identify the
existing evidence without copying host-specific records into source control.

| Private evidence | SHA-256 |
| --- | --- |
| Local 65-test verification log | `01c76a036d36f0bc96f341db3248c3410b03d4f8c967094fb2c725846466763f` |
| Live 14-check acceptance and receipt readback | `6916a99cc8d580d5434e086806d6d774382bd3fc97a4ee85e1eebf3f05ef1249` |

## Preview release boundary

The manifest remains `preview`, and source-preview packaging retains
`releaseApproved: false`. The manual remote-data release gate remains
**unresolved**. The [repository gate](../../scripts/verify_repository.py)
continues to reject `documented-remote` data handling; it has no mechanism to
consume the existing [source-level review](REMOTE-DATA-REVIEW.md) or this live
evidence. The manual preview workflow has not been claimed successful.

This documentation update records functional/source integration. It does not
relabel remote data as local-only, bypass or edit the gate, or qualify a
production release. The source-level review remains a record of its stated
scope; the live API results do not enlarge that scope.
