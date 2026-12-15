# Security and privacy review: Kin Introspection 0.1.0

**Disposition: local preview; release gates remain open.** This is a source review of a bounded synthetic prototype, not approval for deployment, private conversation ingestion, or an event subscription. See `VALIDATION.md` for evidence and unrun checks.

## Assets and trust boundaries

Assets include derived observation signals, model weights, activation histories, context provenance, and optional private journals. Numeric representations and opaque identifiers can still reveal sensitive associations. They are not anonymized conversation data.

The process accepts untrusted JSONL requests and Python API arguments. The packet boundary allowlists 16 signals, bounds their values and provenance, and limits serialized packets to 4,096 bytes. The JSONL request envelope is separately bounded to 8,192 bytes. Semantic judgments supplied by a model remain reported evidence; a caller-provided `measured` flag is not authenticated proof.

The service is single-owner and local. stdio provides no multi-tenant authentication. A future host adapter must establish the authenticated principal, isolate service state and mailboxes, authorize reads and writes, and enforce revocation. Possessing a trace ID or cursor must not grant access. The included MCP module describes a tool contract; it is not registered or deployed.

## Data flow and permissions

Validated packets become 48 numeric coordinates, pass through the small model, and produce measured receipts. The gate records applicable thresholds and all active and inactive outputs. Feedback is an attributed report; recording it neither trains the model nor executes a suggested capability. The context-lineage helper can validate supplied manifests; it cannot enforce ChatGPT's prompt construction or prove that a model followed a source.

The default service accepts synthetic inputs and retains bounded in-memory receipts. Private-derived inputs require an explicit local API choice and separately authorized use. Journaling is off by default. An explicit journal choice creates a new private file with owner-only permissions, bounded size, and visible failure counters. Existing files are not overwritten. A separate read-only inspector observes regular local journal files and exposes incomplete tails rather than claiming they are complete.

No runtime network access, telemetry, update check, cloud synchronization, secret, administrator privilege, or GPU allocation is required. The process opens no listener. CloudEvents and MCP wake hints are formatting outputs only; no webhook is sent and no subscription or scheduler is installed.

## Resource and failure controls

The implementation bounds packet size, JSON structure, record size, retained history, conversation state, cached replies, and journal bytes. Invalid or non-finite numbers are rejected. Oversized JSONL frames terminate that session. Journal saturation or failure stops further disk writes while retaining inspectable in-memory evidence and an explicit failure state. Follow-mode inspection has a finite timeout. Gaps and mailbox-generation changes must be handled by readers.

Model outputs are uncalibrated and advisory. Hidden coordinates have no assigned cognitive meanings. A model-state digest identifies the observed weights and configuration; it is not a signature, proof of truthful remote execution, or a guarantee of useful metacognition. The synthetic training fixture establishes wiring, not generalization.

## Dependencies and build boundary

Runtime and source packaging use Python's standard library with CPython 3.12.16 pinned in `requirements-lock.txt`. The manual-only workflow pins checkout, Python setup, and artifact upload actions by full commit SHA and grants only repository read permission. It performs no publication or host deployment. Running a workflow still requires an explicit operator action and may consume that operator's CI resources.

The source builder includes root Python files, JSON schemas, approved documentation, the manifest, measurements, lock file, and MIT license. It excludes caches, journals, environment files, executables, and unrelated directories. Fixed ZIP metadata and stored entries make the archive reproducible for the same source bytes and commit assertion. The installed package inventory records package names and versions plus general interpreter/platform information; it omits hostnames, filesystem paths, environment variables, and credentials. That inventory still requires human public-information review before distribution.

## Residual risks and release decision

Local code runs with the launching account's filesystem authority; it is not a sandbox. File permissions do not protect against the same account or an administrator. A journal can preserve derived sensitive information until its owner removes it. Multi-process ownership, authenticated deployment, remote access, and live event delivery require a separate review.

The optional journal is a bounded per-run evidence file, not a durable subscription outbox. Automatic recovery or retry of uncertain writes is not claimed. The prototype can observe its own numeric computation, not the hidden internal computation of an external language model.

**The CPython/runtime vulnerability audit, complete canonical-repository privacy scan, clean CI build, and live host/event acceptance have not passed merely because this review exists.** No release is authorized by the preview manifest. Known final test counts and source identities must be filled from actual execution before any release decision.
