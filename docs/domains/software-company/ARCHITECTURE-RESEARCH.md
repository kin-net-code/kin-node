# Isolated Kin domain — architecture and bounded research

Proposed design supporting the single [product brief](PRODUCT-BRIEF.md).
No package, hosting profile or provider account is adopted or deployed here.
The core unit is an isolated Kin domain; Software Company is its first profile.
Packaged Kin components may implement the machinery without requiring external
Kin services. Connected mode adds a scoped home capability pipe to the same
runtime/contracts/configuration, rather than forking the product.

## Core responsibilities and independent portability axes

| Component | Responsibility |
| --- | --- |
| Harness | Load one compiled role/project context and scoped source snapshot; expose approved tools; run model/work/build/test steps inside the selected isolation boundary; bound logs/resources; checkpoint and produce recovery/test receipts. |
| Dispatcher | Choose an eligible inference route and execution runtime from declared capabilities, permissions, capacity and data/cost limits. Own durable admission, leases, cancellation, reconciliation, result custody and retirement. |
| UI / client tool | Submit intent, inspect evidence and retrieve/export work through authenticated APIs. Keep buttons usable independently of conversational style. A home UI or ChatGPT can be added, but neither is required. |
| Project state | Own requirements, decisions, snapshots, task/context versions, job transitions, artifacts and retention. The deployment chooses physical storage; the format remains portable. |
| Permission/tool boundary | Bind identity and scoped grants outside model input. Keep credentials and privileged mechanisms separate from generated code, plugins and task content. Validate before effects and sanitize returned data. |

**Inference portability** replaces model/provider request, response and credential
semantics behind an adapter. **Execution portability** moves the harness,
toolchain and isolation to a different host. **Storage portability** preserves
owner-controlled state, versions, access and recovery while changing its backend
or location. **UI portability** allows another client to use the same contracts.
Passing one proves none of the others. An HF inference endpoint is not a
repository workspace or code sandbox. API compatibility is not evidence of
identical capabilities.

The default route can use the existing HF account, including partners, within
actual limits. Record the actual provider chain. A future strict-hosting profile
can require a verified HF-managed model worker; it must not silently treat a
router or fallback as equivalent. Ordinary product use has no provider-purity ban.

## Minimum common contracts

### Thin domain composition

The first deployment contains only the domain essentials and the Software
Company profile. Use small, versioned capability packages rather than importing
an entire Kin installation. The base provides the job/state and permission
boundaries; the company profile selects its harness, dispatcher, build/test
tools, model adapter, storage, client interface and resolved working roles.
The home capability pipe is optional. This is a proposed packaging boundary,
not an implemented package manager.

Each package declares what it provides, its required interfaces and versions,
resource assumptions, configuration and conflicts. Resolve the selected packages
into one deployment manifest before launch. Missing dependencies, competing
canonical writers and incompatible contracts are explicit errors; loading order
does not decide policy. Packages may declare required permissions but cannot
grant them. Check those requirements against installed grants separately.

For now, maintain a small set of explicit profiles and validate their resolved
manifests. No general inheritance engine or dynamic mixin language is required.
Role contributions likewise resolve into one job-specific brief with conflicts
settled before dispatch. Preserve source/version lineage through both forms of
composition. A smaller deployment must still meet its declared acceptance and
recovery conditions.

These are proposed versioned contracts, not installed endpoints.

| Record | Required content |
| --- | --- |
| Model request | Job/task ID; selected model/route; required capabilities; exact compiled context reference/digest; structured messages/tool declarations; generation, deadline and cost limits; data/egress policy. |
| Model response | Text/typed tool intents; model and actual route/provider when reported; usage with provenance and units; normalized completion/error/timeout; raw-response reference only within retention policy. Unknown fields remain unknown. |
| Job | Stable request/job/attempt IDs; project/source digest; compiled brief digest; runtime/image identity; model adapter reference; protected grant references; resource/time limits; output contract; idempotency and retry policy. |
| Result | Terminal or uncertain state; artifact/diff digests and retained locations; actual commands, exit codes and test evidence; dependency/runtime inventory; model/context versions; effect receipts and explicit limitations. |
| Company instance | Reproducible release, deployment and state schema; project/role context references; eligible model/runtime adapters; tool grants; limits, export and retirement policy. |
| Storage adapter | Profile, owner/access policy, canonical namespace/version, scoped retrieval, untrusted-result staging, validation and version-checked commit, retention, backup/export and key-custody/recovery evidence. |

An instance manifest may have this shape; null values are unresolved inputs,
not permission to launch:

```yaml
schema: company.instance/1
release_digest: null
project_snapshot_digest: null
compiled_context_digest: null
inference_adapter: null
execution_profile: null
state_backend: null
tool_grant_refs: []
limits: null
data_and_egress_policy: null
export_format: company.export/1
retirement_policy: null
```

The dispatcher is a trusted service, not a prompt. A worker receives only the
short-lived capability needed for its job, not a broad provider token. Generated
code is confined to the project workspace and cannot rewrite the dispatcher,
policy, credentials or another project. One serialized writer and a small
durable ledger are a reasonable initial design; validate the selected backend's
actual atomicity, crash and lease behaviour. An object-storage mount is not
automatically a transactional database.

The optional home pipe is a named capability adapter with authenticated identity,
explicit scope and versioned request/result contracts. Link loss preserves
independent execution; affected jobs enter a durable dependency-wait state.
Reconnect only after revalidating current authority and uncertain effects.
Neither connection discovery nor retry expands authority or creates federation.

Storage supports three explicit profiles: **external sovereign** (client
computer, NAS or another owner-controlled store); **co-located durable private**
(all project, memory, job and result data may live inside the portable company
environment); and **hybrid** (declared authority per dataset and a defined sync
policy). Co-location does not require an external broker. The trusted storage
writer can belong to the same deployment, while remaining outside generated
code's authority. Each profile must prove persistence, access, restore and export;
an ephemeral worker filesystem is not accepted as durable storage.

Remote storage uses scoped authentication and TLS, not an unrestricted share or
administrator credential. Stage untrusted artifacts, check schema/content/digest
and expected version, then commit under the applicable grant. Avoid two
uncoordinated writable authorities. Encrypted offsite snapshots with owner-held
keys are an option for recovery, not proof that a provider cannot see context
while performing inference. Record the context sent and applicable provider
policy.

Keep prepared inputs/toolchains available through the accepted deployment so
runtime source fetching does not require GitHub. Package UI assets with the
release where practical. Export source, manifest, state schema, context
provenance and receipts in documented formats; exclude active secrets.

## First deployment research: HF Jobs versus private Docker Spaces

| Primary source | Verified capability / limit | Proposed use |
| --- | --- | --- |
| **HF-JOBS-01 — [Jobs guide](https://huggingface.co/docs/huggingface_hub/guides/jobs)** | Runs a command/image on selected compute, exposes job status/logs and bounded execution. The guide requires authenticated, eligible credited access; it does not prove this user's entitlement. | Prefer evaluating Jobs for the first finite build/test worker. Store results durably before retirement. Disable blind retries for uncertain effects and verify actual isolation/egress controls. |
| **HF-SPACES-01 — [Docker Spaces](https://huggingface.co/docs/hub/spaces-sdks-docker)**; **HF-SPACES-02 — [visibility and lifecycle](https://huggingface.co/docs/hub/spaces-overview)** | Docker Spaces support custom applications. Private Spaces limit access to owner/collaborators. Compute creation has plan conditions; pushes rebuild/restart the app. Ephemeral disk is not the durable state contract. | Candidate UI/coordinator or longer-lived harness endpoint, only if available account terms fit. Keep generated builds out of the coordinator's credential-bearing process. An always-running service adds lifecycle work. |
| **HF-STORAGE-01 — [Storage Buckets](https://huggingface.co/docs/hub/storage-buckets)** | HF documents mutable, non-versioned object storage for checkpoints/logs/artifacts. | Candidate artifact/checkpoint store. Implement immutable digest-addressed exports and test restore; do not infer version history, backup independence or database semantics. |
| **HF-ROUTING-01 — [Inference Providers](https://huggingface.co/docs/inference-providers/index)** and [provider routing](https://huggingface.co/docs/inference-providers/providers) | HF's documented inference interface routes requests to providers; language-model routes can involve OpenRouter/partners. An HF credential or URL does not identify the compute owner. | Convenient default within the existing-account constraint. Record route/data handling, apply project limits and disclose unknown hosting. A stricter deployment must verify its selected route rather than assume it. |

**Provisional recommendation:** evaluate a thin client plus one finite HF Job
worker first; add a private Space coordinator/UI only where its availability
and lifecycle meet the actual consumer contract. Persistent state, model access,
billing limits and cleanup remain acceptance prerequisites. This is a design
comparison, not a launch recipe or evidence that compute is free.

## Other reusable components

| Primary source | Applicability and tradeoff |
| --- | --- |
| **OWUI-01 — [Open WebUI permissions](https://docs.openwebui.com/features/authentication-access/rbac/permissions/)** | Candidate optional chat UI. Its documented application permissions are additive; provider least privilege is separate. Python Tool creation/import is described as shell-equivalent access. Keep privileged company controls outside that plugin process. |
| **LC-01 — [LibreChat MCP](https://www.librechat.ai/docs/features/mcp)** | Candidate optional client for a narrow tool gateway. Ordinary chat can expose every tool of a selected server; agents allow tool selection. The inspected page is Latest (dev), so pin/test a real release. UI selection does not grant action authority. |
| **LETTA-01 — [Letta deployment](https://docs.letta.com/agent-sdk/deployment)** | Candidate session/memory runtime. Docs distinguish local state from cloud-backed state even when execution is on the user's computer. Verify the selected backend and export; it cannot silently become a second project-state authority. |

No candidate is required to prove the first slice. Reuse only after a small
experiment demonstrates a concrete benefit over the minimal company components.
External source inspiration does not import an entire platform or policy.

## Evaluation, residency and recovery

Use a small authorized client journey with explicit acceptance, plus labelled
synthetic malformed-input and permission cases. Measure real task/build/test
success, valid tool arguments, supported recall versus invented memory, style
preferences, context retention, latency and approved resource/cost use.
Record model, context and runtime versions. Changing models preserves portable
records and tested behaviour; it makes no claim of identity transfer or parity.

Inputs, results and derived summaries carry data classification. The selected
adapter checks destination and granted policy before transmission. Compatible
API formats do not erase provider differences. A clean result scan is not an
authorization decision, and logs must not become a secret export channel.

Restore a known release and exported state to a clean execution environment.
Validate artifact hashes, retain job/effect receipts and reconcile uncertain
attempts before resuming. Re-enrol scoped credentials through the trusted
operator path and revoke superseded capabilities; restoring a backup does not
restore valid authority automatically. Test local export/recovery independently
of the active HF account. HF alone remains a provider/account failure domain.

This note uses current official documentation and local design reasoning.
No live account access, persistence, model suitability, isolation, cost or
cross-provider portability has been accepted. Those unknowns are recorded in
the product brief rather than replaced by deployment promises.

## Watchdog integration contract

The dispatcher must attach an external watchdog to each owned worker. Enforce
wall time independently of heartbeat/progress traffic and receipt I/O; track
heartbeat timeout, claimed-progress idle, cancellation, exit and output bounds
separately. Worker assertions are not verified progress. Kill only a currently
owned execution identity/process group, retaining its ownership anchor through
cleanup; never act on a stale receipt PID.

Bound private lifecycle metadata and optional separately retained untrusted
stdout/stderr. Keep run/attempt IDs, context/runtime identity, timings, terminal
reason, last liveness/claimed progress and artifact receipts. Persist state and
partial outputs; storage failure must not skip cleanup or become a success
claim. A supervisor's own death leaves possible orphan/effect uncertainty and
requires host/provider fencing and reconciliation before replay. Timer expiry
is not rollback, product acceptance or exactly-once execution.

A local POSIX experiment now exercises these mechanics with synthetic children.
Its process groups are not hostile-code isolation; escaped sessions and remote
effects remain outside that boundary. Production must establish state custody,
aggregate retention, service recovery and the equivalent HF/provider lifecycle.
The worker termination deadline is distinct from a bound on blocked storage or
supervisor return time. No universal dispatch integration is claimed yet.
