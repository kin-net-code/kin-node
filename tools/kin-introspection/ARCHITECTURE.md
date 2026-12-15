# Introspection: a bounded first implementation

## Purpose and current status

Introspection is a high-priority ongoing Kin project. Its purpose is to make the system's operation inspectable, support accurate self-assessment, and eventually test whether better self-observation produces better cognitive strategies. The first deliverable is a small local Python program. The cockpit's normal operation must not depend on the distant RTX host or any inference provider. The program does not require a GPU, and it has **not been deployed to the RTX host**.

This document defines one local implementation increment. The trainable network is a controlled experimental instrument. Deterministic synthetic tests can establish that its computation and observations agree; they cannot establish semantic understanding or useful metacognition. Neither a numeric trace nor a generated explanation provides access to the underlying ChatGPT model's private computation.

## Represent the input before choosing compression or transport

First decide what the program needs to know, how that information was obtained, and what remains unknown. Byte limits, feature compression, storage boundaries, and transport follow from that representation. A smaller packet is not necessarily a more truthful or more private one.

The current input contract is a strict JSON packet of at most **4,096 UTF-8 bytes**, with **16 allowlisted signals**. A signal has a finite numeric value in `[0, 1]`, or is unknown, together with `measured`, `reported`, or `unknown` provenance. Arbitrary additional fields and free-form conversation text are outside this contract. The signal vocabulary, order, and representation version must remain explicit.

The network receives 48 coordinates: 16 values, 16 known-value indicators, and 16 reported-value indicators. An unknown value uses a zero numeric placeholder and a zero known indicator. A known zero retains a one known indicator. Reported values additionally set the reported indicator. This preserves the difference between "observed false or absent" and "not known."

| Input class | Numeric coordinate | Known indicator | Reported indicator |
| --- | --- | --- | --- |
| Measured value | Supplied value | 1 | 0 |
| Reported value | Supplied value | 1 | 1 |
| Unknown | Placeholder 0 | 0 | 0 |

The provenance label describes the supplier's evidence claim. A flag submitted through an untrusted boundary is not an authentication mechanism or independent proof. A model's interpretation of the current conversation is reported input, even when it sounds certain. Numeric measurements require an identifiable measuring operation; semantic judgments do not become measurements by being expressed as numbers.

The allowlisted packet limits accidental collection. It does **not** anonymize the source material. Features, timestamps, correlations, and activation histories can remain sensitive. Private inputs and traces stay out of public Git.

## Observe the computation that actually occurred

A generic small multilayer network consumes the numeric representation. An observation is bound to the actual forward pass and the exact weights/configuration digest used for that pass. The digest identifies a model state; it does not certify the model's quality or the honesty of a remote process.

The inspector exposes all output scores, including inactive outputs, applicable thresholds, previous state, and entered/retained/exited/inactive transitions. Numeric hidden activations and output logits provide a deeper inspection view. Hidden units retain numeric identities; cognitive names are not assigned without evidence. Scores remain explicitly uncalibrated.

Receipts distinguish:

- **Measured computation:** numeric state, model digest, elapsed operation time, and the gate decision that actually occurred.
- **Reported execution or outcome:** an attributed claim that a capability ran, failed, helped, or was missed. Recording a report neither executes the capability nor verifies its benefit.
- **Unknown:** missing input, unavailable evidence, or an outcome not assessed.

A threshold crossing is an exact explanation of a gate transition. It is not, by itself, an explanation of why a cognitive strategy was appropriate. A future diagnostic intervention must record what was changed and what changed in response. Automatically treating the system's own favorable descriptions as training labels would defeat that distinction.

The observer retains bounded memory and offers an optional private JSONL journal. Inspection returns detached records. Sequence and run identifiers expose gaps, and journal failures remain visible. A per-run journal is local evidence storage; it is not a claim of restart-safe event delivery. Inspection must not change model predictions or training updates.

## Deterministic cockpit, optional semantic assistance

The default cockpit path is local, deterministic Python. Established lessons from prior conversations and versioned operating requirements become explicit reviewed rules, with their source lineage preserved. This path assembles the mandatory context and supplies a usable frame even when the RTX host or every optional model is unavailable. Missing mandatory source material is a visible context-integrity problem; an unavailable model is not a reason to discard requirements or block an otherwise complete frame.

A text-capable LLM or semantic encoder may supplement the rules where semantic recognition adds value: proposing task classifications, relevant optional memories, or uncertain associations. Its output remains a bounded, attributed proposal. Deterministic policy validates it, resolves conflicts, and retains the mandatory context. Provider choice, timeout, failure, and fallback should be inspectable. The current small neural network consumes the 48-coordinate numeric representation; it does **not** read conversational text or replace the context compiler. Comparative tests must report the deterministic baseline and model-assisted results separately.

"Hugging Face" can mean two distinct options: obtaining version-pinned model files for a separately configured local runtime, or calling a hosted inference provider. The Hub supports revision-specific downloads and local caching.[7] Inference Providers documents Python clients and an OpenAI-compatible API, making a provider adapter technically plausible.[8] A hosted API still depends on network connectivity, authentication, and provider service; documentation of an interface is not a verified availability guarantee. Neither option becomes a cockpit prerequisite. This research does not authorize new model downloads, hosted inference calls, credentials, spending, or deployment.

## Kin events are independent of MCP

The internal event contract uses a **CloudEvents 1.0 envelope** around typed Kin data. Source identifiers must not disclose real network locations. The initial local event log is sufficient to exercise production, reading, cursors, and adapter behavior. It is not a deployed distributed event bus.

Kafka is an optional later transport for the generic Kin event bus, not a dependency of this increment. The CloudEvents specification separates event representation from delivery protocols, which permits that choice to remain open.[1]

MCP has two possible roles:

1. **An adapter:** a narrow tool request submits the permitted input representation, and read tools return receipts or inspection state through the existing authorized connection.
2. **A wake hint:** a compact event points to a mailbox or cursor; a separately authorized channel retrieves the detailed bus records. The hint must not contain raw conversation content or behavioral instructions. Possession of a hint does not grant access to the referenced records.

The present increment includes a wake-hint formatter. It does not establish a subscription, deliver a webhook, or demonstrate a conversation wake. CloudEvents envelopes and MCP webhook envelopes are separate contracts; an adapter must deliberately map between them.

## Phone conversations, triggers, and frequency

The reviewed OpenAI documentation describes tool requests to an MCP server and server-originated events delivered to a subscribed chat. It does not document a passive feed of every ChatGPT user message to that server. For the first integration, a tool call selects or compiles current-context signals and sends the bounded packet. Interpretation performed by the calling model remains reported evidence.[2][3]

The proposed trigger policy evaluates substantive turns, tool results, explicit corrections, manual inspection requests, or bounded pulses when the corresponding input is available. Every submitted evaluation should produce an internal receipt. External notification is reserved for a meaningful state transition or significant issue, with coalescing, deduplication, and a budget. The observer's own records must not cause an unlimited wake-and-observe loop.

That scheduling and notification policy is **not installed**. No service in this increment silently watches phone chats, and no claimed processing frequency follows merely from having a Python process or an event formatter. The existing bounded wake experiment remains a separate acceptance gate.

OpenAI documents MCP Events for eligible web or desktop cloud conversations and dots; phone initiation needs verification. Receipt acknowledgement is asynchronous and may be batched. Private stdio or HTTP MCP tools can use Secure MCP Tunnel. Actual event discovery and subscription across the selected adapter still require testing.[2][3][4]

## Context lineage on every model invocation

Years of accumulated operating knowledge are useful only when the relevant instructions actually reach the next invocation. Context assembly is therefore a first-class subject of introspection. The target is task-selected context injection on **every prompt**, with an inspectable record of what was supplied, not an assumption that a cockpit happened to load.

Each invocation should compile one coherent role from mandatory base constraints, the applicable task standards, and selected relevant memories. Learned salience may rank optional context within its budget; it must not discard mandatory requirements. Conflicting role fragments require an explicit resolution or a visible blocker before execution. A missing mandatory source must not silently become permission to proceed without it.

The private invocation manifest records source identifiers, versions and content digests; why each considered item was selected or omitted; the compiler and selection-policy versions; resolved conflicts; and the resulting compiled-context digest. It distinguishes an intentionally omitted candidate from a source never examined. The manifest links the invocation to its task and parent so an inspector can trace a behavior back to the context actually supplied. Digests identify content; they do not prove that a model followed it.

Retries, resumed work, and subagents each require their own entry. Reuse of a prior context bundle must retain its lineage and explicitly check whether its mandatory sources are still applicable. For software work, the review retrieved the global [`SOFTWARE-DEVELOPMENT-REQUIREMENTS.md`](https://github.com/kin-net-code/kin-network/blob/main/SOFTWARE-DEVELOPMENT-REQUIREMENTS.md) from `kin-net-code/kin-network`, with Git blob SHA `8430be2080c5c16070c1b823a40b2aec4489f5f6`. The compiler must retain both the source location and content identity; a source pin is not a permanent substitute for freshness checks.

This requirement is not enforced by the current introspection prototype. A Kin-owned guarantee is possible only when every Kin provider invocation passes through a single mandatory gateway that performs compilation and records the manifest. This component cannot modify or guarantee ChatGPT's proprietary prompt-assembly pipeline. Calls outside the verified gateway remain explicitly outside that coverage claim.

## Acceptance for this increment

The local increment is acceptable when independent tests establish all of the following:

- Invalid, oversized, non-finite, or out-of-vocabulary packets are rejected; unknown and known-zero inputs produce distinct representations.
- Captured internals, model digest, and reported scores describe the same forward pass, with observation enabled or disabled producing the same computation.
- All output states are inspectable, conversation state is isolated, and copied inspection records cannot mutate internal state.
- Memory and journal limits are enforced; overflow, unconfirmed persistence, and missing history remain visible.
- Caller-reported execution and outcomes retain their provenance and cannot trigger training or capability execution.
- Local event envelopes, cursor reads, and wake hints preserve correlation without implying delivery or authority; synthetic adapter tests require no external connection.

Passing these tests establishes a working introspection instrument. It does not establish a trained semantic recognizer, calibrated confidence, improved task outcomes, or live operation on the RTX host. Results must name what was actually executed and observed.

Host deployment awaits an explicitly available authenticated operator or host-adapter lane. Broader use additionally requires ownership isolation, authorized reads and revocation, and a successful live wake test. Those are integration conditions, not permissions conferred by this document.

## Research basis and references

Calibration and faithful explanation are different empirical questions. Guo et al. show why classification scores should not automatically be interpreted as reliable probabilities.[5] Turpin et al. demonstrate that generated explanations in their tested language models could omit experimentally induced influences.[6] These results motivate measured receipts and independent checks; they do not establish anything about this prototype's eventual usefulness.

1. [CloudEvents specification, version 1.0.2](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md).
2. [OpenAI: MCP Events](https://developers.openai.com/plugins/build/mcp-events).
3. [OpenAI: Connect and test your plugin](https://developers.openai.com/plugins/deploy/connect-chatgpt).
4. [OpenAI: Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).
5. [Guo et al., On Calibration of Modern Neural Networks, ICML 2017](https://proceedings.mlr.press/v70/guo17a.html).
6. [Turpin et al., Language Models Don't Always Say What They Think, NeurIPS 2023](https://proceedings.neurips.cc/paper_files/paper/2023/hash/ed3fea9033a80fea1376299fa7863f4a-Abstract-Conference.html).
7. [Hugging Face: Download files from the Hub](https://huggingface.co/docs/huggingface_hub/en/guides/download).
8. [Hugging Face: Inference Providers](https://huggingface.co/docs/inference-providers/en/index).
