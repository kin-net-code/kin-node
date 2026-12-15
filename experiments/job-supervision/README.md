# Owned-worker watchdog prototype

Status: local POSIX prototype, **16 offline synthetic tests passed**. It installs
nothing, runs no HF/network job and is not wired into all domain dispatch paths.
Integration with a real controller, provider or service remains separate.

## Contract

A trusted in-process caller supplies a fixed absolute executable/argument vector,
validated `Policy`, protected state directory and canonical UUID run/attempt IDs
to `run_worker`. This is not a remote-shell or model-facing argument API.
The child receives a minimal environment and an inherited telemetry descriptor
named `SUPERVISOR_FD`. Ambient environment variables and credential values are
not deliberately forwarded; the caller's OS identity/privileges are unchanged.

The supervisor creates its own session/process group. A separate deadline thread
sends SIGKILL at the monotonic wall deadline independently of the worker's
heartbeat/progress and main-thread receipt I/O. The monitor separately checks:

- Heartbeat silence: a complete `H\n` frame updates liveness.
- Progress silence: a complete `P\n` frame updates **worker-claimed progress**.
  This is not verified useful work, and repeated claims cannot extend wall time.
- Cancellation, output bound, malformed/excessive telemetry and worker exit.

Durations must be finite positive numbers within the accepted policy range;
idle intervals cannot exceed the wall budget. Boolean numbers are rejected.
Output retention is opt-in, bounded across stdout/stderr, and saved only as
`output.untrusted.bin`. Structured lifecycle logs do not contain arguments,
environment, raw stdout/stderr or exception strings.

`waitid(WNOWAIT)` observes exit without reaping. Cleanup signals only the new
owned process group before reaping its direct child, retaining the PID ownership
anchor. The caller must exclusively own child wait status; custom SIGCHLD
handling is rejected. A test checks that a separately spawned canary survives.

## Optional canonical audit references

The trusted caller may pass `audit_context=AuditContext(...)`. The frozen
dataclass contains only four references; the supervisor validates and snapshots
them before creating attempt state or spawning a worker:

| Field | Accepted format | Meaning |
| --- | --- | --- |
| `request_id` | 1–128 ASCII characters; starts alphanumeric, followed by alphanumerics or `_ . : -` | Opaque canonical request handle, separate from this run and attempt. |
| `request_digest` | Exactly 64 lowercase hexadecimal characters | Caller-supplied SHA-256 of the canonical request. |
| `authority_ref` | Canonical `urn:uuid:<uuid>` or `sha256:<64 lowercase hex>`; at most 71 characters | Reference to an externally retained authority/permit receipt. |
| `context_digest` | Exactly 64 lowercase hexadecimal characters | Caller-supplied SHA-256 of the compiled context. |

The initial durable receipt, checkpoints, final receipt and every lifecycle event
contain the same `audit_context` record. A supplied record is labelled
`references_bound`; omission is explicitly `unbound` with null links. Both carry
`verification: not_performed`. This is trace linkage, **not authentication,
grant verification, digest recomputation or proof of context delivery**. The
canonical controller still owns those checks and records; this helper creates
no new writable request/authority ledger.

Use opaque handles/digests, never prompts, command arguments, URLs containing
credentials or secret values. Format checks cannot prove that an otherwise
valid-looking opaque string is safe to disclose. Inputs must be exactly an
`AuditContext` or `None`; fields must be plain strings. Arbitrary objects,
unbounded/invalid references and malformed digests fail before worker effects.
Existing trusted callers may omit the parameter, but omission does not establish
traceability for a production dispatch.

## State, evidence and recovery

Supply an existing owner-controlled directory with mode 0700. Each fresh attempt
creates a private directory, a bounded lifecycle JSONL file and an atomically
replaced 0600 receipt. Parent/file/directory fsyncs support crash durability on a
filesystem that honours them. Active receipts checkpoint roughly every 0.1 seconds
when the monitor is runnable; final receipts retain run/attempt IDs, elapsed/wall
times, state/reason, exit code, last heartbeat/claimed-progress times and counts,
output accounting and cleanup result. Lifecycle events are bounded to 12 per
attempt; telemetry is aggregated rather than logged verbatim.

Ordinary completion, nonzero exit, heartbeat stall, progress stall, wall timeout,
cancellation, output limit and unknown cleanup/audit outcomes are distinct.
`succeeded` means observed worker exit zero, not accepted product completion.
Receipts explicitly mark external effect outcome and product acceptance as
unassessed. Termination is not rollback or proof that a remote paid/effectful
operation never happened. Existing attempt IDs are refused, not automatically
replayed.

Audit errors cannot bypass owned-worker cleanup. A failed audit marks the result
unknown; a final receipt write failure raises a sanitized error after cleanup.
Partial artifacts remain for inspection. The worker deadline is not a hard
real-time bound on filesystem I/O, process creation, kernel scheduling or function
return: the storage-block regression proves the worker is already dead while
the supervisor is still waiting for receipt I/O.

If the supervisor itself dies, its timer and monitoring also die. A stale
admitting/running receipt is **unknown**, not permission to retry. A host/service
manager must fence old executors and reconcile identity, artifacts and effects.
Do not signal a PID from an old receipt: it may have been reused. Durable final
receipt after supervisor death, orphan recovery and provider reconciliation are
not implemented.

This is not a security sandbox. A child can escape a process group with a new
session; group cleanup cannot stop such escapes or remote effects. Same-UID
fixtures do not prove that workers cannot modify supervisor state. Production
must enforce separate custody/isolation and protect state, policy and code
from the worker. Per-attempt bounds do not bound aggregate disk use: the operator
must supply quotas, retention and protected archival. Do not delete receipts to
clear uncertain ownership.

## Checks

Run from this directory:

```sh
python3 -B -m unittest -v
```

Tests use only trusted local fixture code. They cover normal/nonzero exit,
silence, heartbeat without progress, continuous claimed progress through the
wall deadline, output bounds, cancellation, owned descendant cleanup and canary
survival, policy/state validation, metadata redaction and duplicate-attempt
rejection. Two regressions deliberately block post-spawn receipt fsync and fail
an audit fsync, verifying deadline enforcement and cleanup under storage trouble.
Four audit-link tests check exact pre-spawn/terminal/event retention, canonical
authority reference forms and the maximum request-handle length, rejection of
invalid/unserializable/unbounded inputs before state creation or spawn, and
explicit unbound compatibility when omitted.
No runtime package installation or network access is required.

The prototype uses POSIX waitid/WNOWAIT; it is not a Windows supervisor. Provider
cancellation, HF worker isolation and real deployment acceptance must use their
own verified interfaces. This additive directory may be removed to discard the
offline prototype; there is no installed service to roll back.
