# Single-job durable outbox: offline candidate

The smallest useful baseline is one SQLite row for one reserved job, one
authenticated owner, one subscription and one terminal receipt. No message
bus, model classifier, generic callback dispatcher or always-running process.

Run PYTHONPATH=.. PYTHONDONTWRITEBYTECODE=1 python -m unittest -v in this directory.
14 simulated tests passed with Python 3.13.5 (12 store and two protocol integration tests); no network was used. The integration tests exercise signed challenge, rejected echo, exact event retry with a fresh signature, reopen and unsubscribe, using the real protocol core and a fake receiver. Tests cover
reopen, exact-event deduplication, retry bounds, interrupted attempts, expiry,
ownership, revocation, access loss, minimized event schema and private modes.

The trusted MCP handler must authenticate the principal and supply an
authorization check, validated events.Candidate, and bounded challenge
verification function. The returned integer expiry is the authoritative
refreshBefore (convert to UTC ISO 8601); it is fixed to a 15-minute trial.
Refresh never extends that trial. A revoked trial cannot be reactivated.
Use a protected owner-controlled directory and ancestors. Keys reside in
private local SQLite state, not an encrypted vault. Logical deletion and
SQLite secure_delete do not guarantee forensic erasure.

The trusted terminal-receipt hook must use events.terminal_event and
independently confirm the actual job state; there must be no public generic
enqueue tool. The outbox stores exact event bytes and reserves each of at
most three attempts before sending. A trusted send function must sign with
a fresh timestamp, use the separately reviewed pinned TLS transport, obey
hard time limits and return the protocol core's classified outcome. A
crash or lost acknowledgement can consume an attempt or cause duplicate
delivery with the same event ID; the receiver must deduplicate. A write
lock serializes a bounded send and unsubscribe. Revocation cannot recall
an already transmitted request. The host clock is a trusted input.

This is NOT a deployed subscription service or a full integration test.
Still needed: inspect the actual authenticated adapter and job lifecycle,
wire challenge verification and the transport, test actual TLS and
concurrent revocation/expiry, stage version-bound reversible deployment,
discover the event in ChatGPT, subscribe through the supported user flow,
and demonstrate a real callback acknowledgement and observed chat wake.
Do not change the existing tunnel, services or worker privilege boundary.
