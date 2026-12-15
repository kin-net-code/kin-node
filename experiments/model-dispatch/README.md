# External inference dispatch — Hugging Face first

Status: implemented prototype with offline fixture tests. Live model availability,
credential enrollment, paid execution and deployment are unverified. This slice
starts no service and makes no inference request when imported or tested.

The product requirement is **generic external inference portability**. Hugging
Face is the first adapter because the client already has that account. The
client clarified that avoiding extra accounts and unapproved spending is the
motivation; provider purity is not the default requirement. This directory has
no Kin, home-server, OpenAI SDK/service, GitHub, model SDK or package-download
runtime dependency. Copying the directory preserves the prototype. Current
protected-file implementation requires Python 3.11+ and a POSIX client runtime;
Windows needs an equivalent protected-file implementation or a suitable POSIX
environment before claiming the same custody checks.

## Working interface

`Dispatcher` performs model selection, bounded job planning, permit checking,
exclusive durable attempt creation and sanitized receipts. The small
`InferenceAdapter` interface owns backend-specific model validation, deployment
policy, request mapping, credential format and response parsing.
`HuggingFaceAdapter` uses `HFTransport`; a fake alternate adapter is exercised
offline without Hugging Face wire fields. This is a text-inference boundary,
not an agent harness, VM, Space provisioner or arbitrary code executor.

An installed caller supplies a trusted `Model` catalog, `Policy`, protected state
directory and credential-file reference, token counter, spend/egress gate and
adapter. A `Task` supplies a UUID, allowed task kind, text, explicit acceptable
model keys, required capabilities, minimum context and maximum output tokens.
The caller supplies the authoritative data classification separately. Tasks
cannot supply URLs, credentials, transports, adapters or billing accounts.

Catalog order is the operator's preference among alternatives that meet every
constraint. Required capabilities must be supported by both the model and the
installed adapter; this HF adapter supports text only even when a model also
advertises vision or tools. An exact single-model request has no fallback. No input truncation,
automatic smaller-model substitution, provider discovery or freshness refresh
occurs. Catalog evidence must establish the actual model/provider task support,
context/output limits and supported request parameters, especially `max_tokens`.
Stale metadata is rejected. Evidence is still not a guarantee of availability.
The trusted token counter must include the selected tokenizer and chat template;
word counts and caller-declared token estimates cannot establish this bound.

The default `existing-account` profile permits only explicitly allowlisted
providers and still requires an exact data-egress and spend permit. The optional
`hf-hosted-only` profile rejects this router adapter with
`hf_hosted_route_unavailable`. Current official docs describe chat routing through
OpenRouter; a Hugging Face hostname alone does not prove HF-hosted execution.
Do not claim `hf-inference` supports an arbitrary chat LLM. Dedicated Inference
Endpoints or a controlled Space could provide different hosting contracts, but
neither deployment nor its adapter is implemented here. [S2, S5, S6]

## Exact HF request and response boundary

The adapter sends one `POST` to
`https://router.huggingface.co/v1/chat/completions`. It sends `model` as an exact
Hub model ID plus `:provider`, one user message in `messages`, `max_tokens`, and
`stream: false`. The Bearer token needs Inference Providers permission. A pinned
provider is not replaced by another provider according to current routing docs.
No `auto`, `fastest`, `cheapest`, organization billing override, tool call or
user-selected endpoint is admitted. The OpenAI-compatible wire format requires
no OpenAI account or software dependency. [S1, S2]

The fixed HTTP worker uses TLS verification, ignores proxy environment variables,
does not follow redirects, and does not read error bodies. It has a whole-worker
wall deadline covering DNS, connection, headers and body; cancellation kills
the local worker, while remote execution/billing may remain unknown. Successful
bodies and returned text have separate byte caps. Duplicate JSON keys, compressed
responses, malformed choices, model-identity mismatches, tools, reflected token
values and inconsistent/excess token usage are rejected. A length finish is
`limited`, not complete. Responses are untrusted text and are never executed;
these schema checks are not general content or prompt-injection screening.

## Custody, spending and uncertain outcomes

The credential is read only from the explicitly installed absolute file
reference: regular file, no final symlink or hard link, owner root/current UID,
mode 0600, inside an owner-protected 0700 directory. State has the same directory
boundary. Installer-controlled ancestors, code and caller identity remain
deployment responsibilities. No ambient token, home configuration, literal token
argument or log output is used. Tests create only a synthetic token in a temporary
directory; no host credential is inspected.

Storage may be external and user-controlled, co-located with all project/job data,
or hybrid. Sovereignty means owner control, exportability and access boundaries;
it does not require a home NAS. The operator chooses and protects the ledger path.
Remote inference necessarily shares the selected input under the egress policy.
No zero-retention guarantee is asserted. This adapter implements no NAS connector
or general storage framework.

`reserve(plan)` is an externally enforced boundary, not a model-written approval.
It must atomically authorize the exact request digest and data egress, reserve
the allowed spend against the actual existing billing account, return the
matching `Permit` with reservation/egress references and expiry, and preserve
reconciliation by request ID/digest. A fabricated reference is not a spend cap.
No production implementation or grant for this gate is enrolled here.

The `Permit` API keeps the same fields. Its references now require bounded opaque
syntax: `urn:uuid:<canonical lowercase UUID>` or `sha256:<64 lowercase hex digits>`.
These identify existing nonsecret reservation/egress records; the protected
issuer is responsible for their meaning and nonsecrecy. Raw text, URLs, paths,
bearer-token strings and untyped labels are rejected. Syntax validation does not
prove that a referenced grant exists or authenticate its issuer. Expiry must be
a finite positive Unix timestamp, still valid when checked; boolean values are
rejected.

Before credential lookup or adapter entry, dispatch writes and fsyncs a private
0600 `<request-id>.authority.json` receipt using exclusive creation. Its fixed
`inference-authority-receipt/1` schema contains `request_id`, the exact
`request_digest`, `source: caller-supplied-permit`, validated `reservation_ref`,
`egress_ref` and `expires_at`. Nothing else from the permit is serialized.
The terminal receipt's `authority_receipt` field links the basename and SHA-256
of the exact stored bytes, including the final newline; it is null when durable
authority recording was not confirmed. The API never replaces an authority
receipt. Protected filesystem custody is still required; the digest is a
correlation/integrity check, not an installed authentication system.

Authority-write failure stops before credential lookup or adapter entry and
returns `unknown / authority_receipt_unavailable`: the external gate may already
have reserved budget, and the failed write may have left a partial artifact.
Retain the attempt and reconcile the reservation before considering a new
request. Expiry is checked again after receipt writing and credential preparation.
Neither slow storage nor credential preparation can silently extend a permit.

**`max_tokens` is not a hard dollar cap.** Input, output, reasoning, cache and
service charging rules may differ; quotes can change. Account controls or another
verified external budget mechanism must enforce the authorized bound before live
use. Do not infer free execution from an existing account, credit balance, missing
usage field or a historical price. The code adds no separate provider account
and submits no organization billing override. [S3, S4]

Each request UUID gets an exclusive, fsynced attempt marker before the gate or
network call. The same UUID cannot be submitted again, including after process
restart, a changed payload or a successful response. A crash without a terminal
receipt remains unknown. Timeout, transport failure, redirect, malformed success
and provider error return sanitized unknown outcomes with unverified billing;
none triggers replay. Reconcile using the external budget/provider records before
an authorized caller considers a new request. Do not delete attempt markers to
retry. The installed caller must enforce concurrency, rate and storage quotas and
retain/retire receipts under an explicit recovery policy.

Receipts store selected model/provider/backend and request digest, not prompt,
token or generated text. A returned model ID is an API assertion, not independent
attestation of weights or physical hosting. Live behavior, quality and cost remain
separate acceptance outcomes.

Planning stays side-effect free. The canonical outer controller owns bounded
evidence of requests rejected before admission; a pure planner does not create
durable jobs. That controller also binds authenticated principal, source/context,
this authority receipt, execution/watchdog run/attempt IDs and accepted artifacts.
This patch improves admitted-attempt evidence without supplying those missing
composition, authentication or universal-supervision mechanisms.

## Offline checks

```sh
cd experiments/model-dispatch
python3 -B -m unittest discover -p 'test_*.py' -v
```

The fixtures prove exact selection, unsupported constraints, stale metadata,
provider and deployment policy, token/input/output limits, exact permit binding,
protected-file rejection, restart replay denial, sanitized errors, redirect
refusal, deadline-worker termination, and the alternate backend extension seam.
HTTP and process-boundary tests use controlled mocks; they do not establish live
provider acceptance or deployed host isolation. Existing controls and RTX code
are unaffected. Removing this additive directory rolls back this undeployed
prototype; any future installed journal needs an explicit retention decision.

The authority follow-up adds focused tests for exact request/reference binding,
record presence before credential/transport access, terminal digest linkage,
write failure before and after bytes are written, immutable collision handling,
malformed-reference redaction, and expiry during receipt/credential preparation.
Current local suite: **28 offline tests passed**.

## Official sources checked 2026-12-15

- **S1:** [Chat completion](https://huggingface.co/docs/inference-providers/en/tasks/chat-completion) — request/response fields and token permission.
- **S2:** [Routing](https://huggingface.co/docs/inference-providers/en/routing) — model suffix and pinned-provider behavior.
- **S3:** [Hub API](https://huggingface.co/docs/inference-providers/hub-api) — `GET /v1/models`; optional provider status, context length, output limit, supported parameters and pricing. These are discovery inputs for reviewed catalog enrollment, not automatic authority.
- **S4:** [Pricing and billing](https://huggingface.co/docs/inference-providers/en/pricing) — account charging, organization controls and the specific limitations of HF Inference.
- **S5:** [Providers](https://huggingface.co/docs/inference-providers/en/providers) — partner execution and distinct `hf-inference` tasks. The former provider-specific HF Inference URL redirected here during this review.
- **S6:** [Dedicated Inference Endpoints](https://huggingface.co/docs/inference-endpoints/main/en/about) and [Spaces](https://huggingface.co/docs/hub/spaces-overview) — separate model hosting and application-compute products. They are not capabilities acquired by calling chat completion.

These moving documents describe service contracts; the catalog requires its own
current evidence, review expiry, capability assessment and local authorization.
