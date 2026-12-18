# Security review — provisional single-owner command runner

Status: source review and local synthetic execution tests; not a production
release, deployed authentication boundary, or remote-host acceptance.

## Assets and trust boundaries

Assets are the operator account's files, processes and network permissions,
private job records, host responsiveness, and independent human recovery.
The trusted launcher owns authentication and gives its authorised owner client
exclusive access to a private stdio pipe. An in-process opaque principal binds
the shared API; it does not independently authenticate remote users. Request
fields cannot select an actor, target host, environment, executable or root mode.

The command is intentionally executable shell text. It is not treated as a
safe data string or restricted DSL. The OS account is the substantive authority
boundary. A cwd prefix check is not a sandbox. Public HTTP exposure or anonymous
pipe forwarding would grant command execution and is outside this prototype.

## Data and resources

The child gets an explicitly constructed minimal environment and no stdin.
The launcher must separately keep transport/admin secrets outside its account;
environment filtering alone cannot protect readable credentials on disk.
No telemetry or network request is made by the adapter, but submitted commands
can perform network operations permitted to their account. This is an explicit
product capability and must match the installed standing grant.

Commands are bounded in input size, concurrent count, runtime and retained
output. A private SQLite ledger persists deduplication before dispatch. It
stores a hash rather than raw commands; bounded output and relative paths can
still be sensitive and remain private. The default `max_jobs=0` retains all
receipts on disk without a lifetime command quota; per-receipt output stays
bounded but total private history is unbounded. This explicit prototype choice
preserves every request ID and result after the former 128-record operational
outage. An owner can configure a positive retained-receipt ceiling, which
reports `capacity_full` without admitting fresh work. No automatic retry,
deletion or eviction loses uncertain requests. Disk capacity and retention need
operator management; disk-write uncertainty continues to block execution.
No claim is made that arbitrary commands cannot consume disk outside the ledger.

## Failure and cleanup

Process-group ownership is maintained until cleanup and final child reaping.
This limits accidental cross-job signalling; it does not contain deliberate
session escape. Timeout, cancellation and normal close clean the owned group,
not external effects. Unexpected process death leaves interrupted records
unknown. The instance lock prevents concurrent runners over the same database.
Storage uncertainty must block new execution rather than permit silent replay.

Arbitrary commands running under the same UID can modify readable/writable
runner code, ledger or files. The ledger is not tamper-proof. A malicious owner
client can use all of its granted account powers. Isolation from untrusted code,
protected audit custody, cgroups, quotas and durable service recovery require
a separately reviewed deployment. No automated privilege enrollment is included.

## Dependencies and release

Runtime/build: CPython 3.12.16 standard library only; no third-party packages.
The manual verification workflow pins actions and interpreter. The repository
gate screens the staged source; semantic review remains necessary. Clean hosted
build and interpreter/OS vulnerability audit are not claimed by a local test.
Source packaging emits checksum and dependency inventory with releaseApproved
false. Preview use and a production release are separate decisions.

## Recovery

Stop the stdio launcher normally to cancel its active command. Preserve the
private ledger when a result is uncertain. Revert to the previous known source
revision without deleting receipts or changing account/tunnel policy. Human
access and the existing management connection must remain usable independently.
