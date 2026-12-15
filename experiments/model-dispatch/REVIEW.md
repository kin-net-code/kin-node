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
