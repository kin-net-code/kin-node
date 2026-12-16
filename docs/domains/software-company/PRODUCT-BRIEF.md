# Isolated Kin domain — Software Company profile

**Status:** proposed product and acceptance contract. Documentation/research only;
nothing has been deployed, purchased or connected. The delivery lead will attach
this brief to the canonical parent work record.

**Development approach:** start standards-aware and use a short prototyping
notice for new bounded investigations. Adopt further requirements selectively
as their value becomes clear, especially when a client-noticed problem would
have been prevented. These acceptance conditions describe the intended
delivered capability; an offline experiment need not complete the whole product
journey before proceeding. Preserve existing component guarantees and satisfy
the relevant effect and operational conditions before live use. Announce
material mode changes briefly; discuss only choices that need it. See the
[adopted procedure](https://github.com/kin-net-code/kin-network/blob/1139630c84030fcf25887507bc15dfb58854a765/docs/engineering/STANDARDS-TAILORING.md)
and [repository adoption record](../../../STANDARDS.md).

## Outcome and boundary

A user launches an **isolated Kin domain**, selects the **Software Company
profile**, connects a client interface/tool and develops software through its
models and execution workers. The reusable machinery contains a **harness,
dispatcher, UI, durable state and permission/tool boundary**. Standalone means
no external Kin services, civilization or home network are required. Packaged
Kin components and self-contained role definitions are allowed; they must not
silently depend on an external membership or control plane.

The initial package is deliberately thin: only domain essentials, the necessary
company tooling and the Software Company profile itself. Explicit versioned
capability packages resolve into one checked deployment manifest, and role
contributions into one resolved worker brief. Optional packages cannot silently
import the rest of Kin or enlarge their own permissions.

Hugging Face is the preferred first adapter/deployment because the user wants to
avoid creating additional accounts, bills and setup. Routed partner inference
through an existing HF arrangement is acceptable within actual permissions,
data policy and spending limits. This is not a provider-purity requirement.
Generic external inference portability is a core feature: later providers sit
behind the same model/task/receipt contract.

No separate OpenAI or GitHub account is required to operate the first product.
Development source may be hosted on GitHub; the delivered runtime must accept a
local/HF project snapshot and retain/export work without depending on GitHub.
ChatGPT and other clients are optional adapters. A connected configuration adds
an authenticated, scoped capability pipe back home. It uses the same runtime,
contracts and configuration model, not a separate product fork. Its absence
cannot prevent independent work or create wider authority/federation.

This supersedes both the earlier home-centred core and the interpretation that
standalone forbids packaged Kin components. [The mode relationship](KIN-RELATIONSHIP.md)
describes isolated and connected deployment of the same domain machinery;
Software Company is its first profile, and home operations can use another.

## Requirements and acceptance

| ID | Requirement | Consumer acceptance |
| --- | --- | --- |
| SC-01 | Isolated domain with Software Company profile and usable client interface. | Launch, dispatch, inspect, cancel where supported and retrieve a project without external Kin/home services. Packaged components resolve locally. |
| SC-02 | Provider-neutral inference contract; HF first. | Declare model capabilities and route; normalize outputs, usage, errors and receipts. A second adapter can be substituted without changing project state or tool permissions. This substitution remains untested. |
| SC-03 | Separate inference from code execution. | A coding model proposes work; an isolated harness builds/tests it. An inference response is never counted as executed code or a test result. |
| SC-04 | One compiled project/task context per worker. | Record exact source, requirements, role/context digest, tool scope and receipt before work. Preserve preferences and useful memory by provenance/evaluation, without identity or model-parity claims. |
| SC-05 | Typed tools and external permission enforcement. | Trusted mechanisms bind principal, allowed actions, resource scope and limits before effects. Untrusted source, generated code or model text cannot grant authority. |
| SC-06 | Durable lifecycle and reproducible handoff. | A stable job ID links source, context, execution/model versions, artifact/diff and actual test receipt. Closing a chat/UI does not erase work. Restore/export succeeds. |
| SC-07 | Prefer existing accounts and bounded costs. | Confirm usable provider entitlements, credentials, capacity and limits; do not assume free availability or acquire another service implicitly. |
| SC-08 | Sovereign storage profiles and independent recovery. | Choose external owner-controlled storage, a co-located durable private store containing all company data, or a declared hybrid. Verify ownership, access, durability, backup/export and key custody; recover release/state and re-enrol/revoke authority explicitly. |

SC-01/02/07 reflect the latest owner clarification. The remaining implementation
contracts make that outcome testable; they are proposed acceptance, not evidence
that the product exists.

## First complete slice

**Complete one small, defined software project through the standalone company.**
Use a benign project snapshot and explicit user-facing acceptance cases. A small
CLI/tool with a bundled toolchain is sufficient for the first journey; the
result must be a usable deliverable, not merely a model answer.

1. Launch a known company release using the client and available HF resources.
   Load a project from local upload or HF storage; no runtime GitHub fetch is
   necessary. Record the instance manifest and granted limits.
2. Submit the project brief through the UI/tool. The dispatcher chooses an
   eligible model route and isolated execution profile. Retain one complete
   compiled worker context and its receipt.
3. The harness edits only its scoped workspace, runs the agreed build/tests,
   and records real exit codes and bounded logs. It receives no broad account,
   Kin or personal-memory credentials.
4. Return source/diff, runnable artifact where applicable, dependency/runtime
   inventory and test receipt. Save them with the job record in accepted
   durable storage, then provide a verified local export.
5. Close the client, reconnect and recover the same work. Exercise a worker
   restart/failure and distinguish completed, failed, cancelled and uncertain
   states without silently duplicating effects.
6. Retire the worker and revoke its delegated capability. Demonstrate that the
   retired capability cannot be reused and the saved artifact still restores.
7. Run the journey with external Kin/home services disconnected and without requiring
   separate OpenAI or GitHub credentials. Record the actual inference/provider
   chain rather than claiming HF-owned compute from an HF URL.

This accepts the first end-to-end slice. It does not establish general coding
quality, arbitrary hostile-code containment or unlimited autonomous operation.
A later adapter-only acceptance changes the inference provider while retaining
the same job, permission and result contracts. Execution-host portability has
its own later restore/build acceptance.

## Connected-mode acceptance

Use the same accepted release and profile with one configured, authenticated
home capability pipe. Run one bounded software task that consumes exactly one
delegated home capability and returns its artifact and receipt. Disconnect the
pipe: an independent task must still complete, while the home-dependent task
waits durably with an explicit dependency state. Restart and reconnect, recheck
the current grant and resume without duplicating an effect. Revoke the grant and
show that subsequent use is rejected. Retire the worker without losing results.
Connection, reconnection or a helpful model cannot widen scope, import private
memory automatically or establish federation. This is configuration of the same
domain, not a second implementation.

## Readiness and dependencies

| Provider capability | Required contract | Current status / blocker |
| --- | --- | --- |
| Existing HF account/access | Verified eligible compute, inference, storage and protected authentication under actual limits. | Preferred starting route; usable credentials, credits, plan entitlements and runtime capacity are unconfirmed here. Blocks live HF acceptance. |
| Inference adapter | Explicit capabilities, model/route identity, bounded requests, normalized response/usage/error receipt. | Separate implementation work is underway; no accepted live inference claimed by this brief. Blocks the cognitive journey. |
| Execution harness | Pinned release/toolchain, scoped project input, isolation, resource/egress limits, actual tests and cleanup. | Design proposed; provider isolation/capacity acceptance is unverified. Inference access alone does not supply it. |
| Dispatcher and state | Durable lifecycle, eligibility, limits, grants, restart/reconciliation and artifact custody. | Not established by a prototype or UI badge. Blocks durable end-to-end claims. |
| UI / connected tool | Authenticated submit/status/result/export, safe rendering and useful errors. | A thin interface can precede a full chat application. It must exercise the actual dispatcher. |
| Kin, RTX, NAS, ChatGPT | Optional adapters with separate consumer acceptance. | Not blockers for the standalone slice. No implicit access or migration. |

Avoid a cycle where the model must provision its own authority or repair the only
working interface. Bootstrap and recovery are deterministic operator paths.
Scheduling later uses the same durable jobs with explicit due-time, overlap and
missed-run policy; a general event bus is not required for the first slice.

## Operation, data and forecast

Keep project source, decisions, context versions, memory, job transitions and
results in user-controlled logical state. Sovereign means owner control, access
and export, not a mandatory physical location. Support an external store on the
client computer/NAS, a durable private store inside the portable company
environment containing all its data, and a declared hybrid. Neither home
availability nor an external broker is mandatory for the co-located profile.
Storage, model/compute and UI adapters are separate choices. Establish the
canonical writer, durability, backup/export and key custody for each profile.
Store secrets separately, scoped to the adapter or execution boundary. The model
does not receive the dispatcher's account token.

Remote retrieval/result return uses authenticated, scoped TLS connections, not
an unrestricted NAS share. Stage generated artifacts as untrusted input, validate
them and use policy-authorized, version-checked commits to canonical state.
Protected offsite exports may use owner-controlled encryption keys; encryption
at rest does not hide active inference context from the executing provider.

Record permitted data destinations and actual routed providers. A project may
choose a stricter hosting/residency profile, but it is not the default product
rule. Scan/label returned data before reuse; scanning does not establish trust
or replace authorization. Preserve provenance for generated memory and
corrections. Never upload unrelated private context simply because it exists.

One compiled Lead Architect role covers software and infrastructure design.
Product/delivery owns the brief and evidence; engineering builds; independent
review checks consequential boundaries; operations owns recovery. These are
ordinary accountabilities resolved within the domain; no external office or
membership service is needed to run the profile.

**Forecast: not yet forecast.** Live access, model/execution suitability, durable
storage and named implementation/review capacity have not been measured.
Next checkpoint: select a small project and verify the provider capability
contracts, then estimate that bounded integration slice from evidence.
No delivery date or spending commitment is invented.

See [ARCHITECTURE-RESEARCH.md](ARCHITECTURE-RESEARCH.md) for the proposed contracts,
manifest and current primary-source comparisons.

## Required task supervision and audit

Every dispatched task declares an enforced execution deadline or monitored
liveness lease outside its worker. Long-running or multi-stage workers require
an unconditional wall deadline and separate heartbeat/progress-idle checks;
short bounded tasks can use a hard deadline with start and terminal receipts.
Provider-specific liveness signals must be explicit. Bound output and provide
cancellation where the execution interface supports it. Heartbeat is liveness,
not progress; worker progress claims remain labelled as claims unless independently
verified. No heartbeat or claim extends a hard worker deadline.

Retain private bounded lifecycle logs and durable receipts linking run/attempt,
context/runtime, timings, state/reason, last liveness/progress and partial artifacts.
Exclude credentials, command arguments and raw private content from structured
logs. Supervisor loss or uncertain effects require fencing/reconciliation before
retry; no exactly-once or rollback claim follows from a timeout. Deployment
acceptance must prove this path supervises every actual dispatched task. The
local POSIX prototype and synthetic tests are component evidence only.
