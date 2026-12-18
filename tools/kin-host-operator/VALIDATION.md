# Validation scope

The source increment is a provisional implementation, with a stable generic
command interface. The local suite passed 31 tests with no failures, errors or
skips, including a separate-process MCP stdio marker submission, independent job
readback and duplicate suppression. No live host deployment, metadata refresh, root enrollment, network
mutation, paid request or inference job is part of this validation.

The tests use private temporary directories, synthetic request IDs and harmless
local shell commands. They distinguish command execution, return-code evidence,
duplicate suppression, uncertain recovery, cancellation, timeout, output limits,
principal checks and MCP lifecycle behaviour. Host acceptance remains pending.

The receipt-capacity regression executes 130 sequential real commands, retains
every receipt, restarts on the same SQLite database, reads the earliest/latest
receipts and resubmits their request IDs without additional side effects. A new
command then runs after restart. A separate case fills an explicitly finite
ledger and reopens it with unlimited retention without deleting rows. The real
MCP stdio test exercises `--max-retained-jobs 1`, distinct `capacity_full`
reporting and duplicate replay while full. Negative and noninteger limits are
rejected. Existing single-concurrency, timeout, cancellation, output-bound and
unknown-restart tests remain passing.

The manual workflow is staged but has not been dispatched in this increment.
A complete base-repository/history privacy scan and clean-runner release audit
remain outside the local staged-source check. No production release is approved.

The copied canonical repository gate reports one explicit unmet release gate:
`kin-host-operator requires an explicit remote-data review`. Its current code
rejects every non-local data-handling declaration without a review-record input.
The manifest honestly declares remote command/result exchange; it was not
changed to local-only to turn the check green. The explicit source-level review
is recorded in REMOTE-DATA-REVIEW.md. No other staged-source issue was reported.
Host-specific authenticated routing, account permissions and data custody remain
deployment checks. The canonical gate has not been weakened or bypassed; this
commit is a prototype, not a release promotion.
