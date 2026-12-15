# Portable inference review

Status: source and offline contract review. No live credentials, paid inference,
model-quality evaluation, service deployment or provider acceptance was observed.

An independent coordinating reviewer inspected the dispatcher, credential and
transport boundaries, response normalization, tests and source notes. The first
implementation has a generic adapter interface but only one actual provider
adapter, Hugging Face. The alternate backend is a test fixture.

## Correction verified

The model catalog could advertise capabilities that the installed adapter did
not implement. Checking the catalog alone could admit a task requiring vision or
tools while constructing a text-only request. The adapter now declares its
supported capabilities, and eligibility requires both sets to satisfy the task.
The regression uses a model advertising text, vision and tools and rejects the
unsupported requests before an attempt, spend reservation or transport call.

## Authority receipt follow-up

The earlier implementation checked permit correlation references but did not
retain them. The follow-up preserves the `Permit` and dispatcher signatures
while narrowing references to canonical UUID URNs or SHA-256 references. It
validates the exact request binding, reference syntax and expiry before writing
any permit metadata. A write-once private authority receipt precedes credential
lookup and adapter entry; a terminal link binds the exact receipt bytes.

Six focused regression tests bring the local suite to **28 passing offline
tests**. They exercise ordering and exact binding, private modes/digest linkage,
failure before and after authority bytes are written, retained existing evidence,
malformed metadata without echo, and expiry after receipt or credential work.
Authority durability failure prevents dispatch, remains uncertain and cannot be
automatically replayed. Existing no-replay and provider-uncertainty checks remain.
The coordinating reviewer independently inspected the source/test diff against
preview revision `238038f` and reran all 28 tests successfully at 07:38 UTC on
2026-12-15, reporting no new blocking finding within the protected-caller scope.
This establishes source review and offline evidence; live composition acceptance
remains separate.

References are correlation metadata supplied by a protected issuer, not bearer
authority. Their syntax alone proves neither existence, nonsecrecy nor issuer
identity. Actual authentication, spend/egress enforcement and filesystem custody
are still external requirements. Pure planning remains side-effect free;
pre-admission decision auditing belongs to the canonical outer controller.
No complete operational audit chain, authenticated principal binding or universal
watchdog integration is established by this follow-up.

## Deployment limits

- The caller must supply an authenticated composition boundary, a valid catalog,
  model-specific token accounting, real spend/egress enforcement and protected
  credential/state installation. Actor identity and a budget reference cannot
  be supplied by model text.
- The first adapter carries one bounded text completion. Tool calling, streaming,
  multimodal input and external worker execution are outside this slice.
- Attempt and receipt files preserve request correlation, not generated output.
  The surrounding storage adapter must durably retain accepted results when its
  product contract requires recovery after disconnect.
- Unknown outcomes require reconciliation; the prototype never automatically
  resends a paid request. A local deadline does not cancel remote billing.
- File checks rely on trusted ancestors, code and host isolation. POSIX file
  custody is not a portable Windows implementation or a code-execution sandbox.

The full domain journey still requires actual model access, execution, storage,
UI and recovery evidence. Source code and offline checks do not establish that
deployment. Existing-account routing and optional hosting restrictions retain
their distinct meanings; an HF URL does not identify the physical model host.
