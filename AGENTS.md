# Working on Kin Node

Before implementing, read the current organization-wide
[software requirements](https://github.com/kin-net-code/kin-network/blob/main/SOFTWARE-DEVELOPMENT-REQUIREMENTS.md)
and [contribution procedure](https://github.com/kin-net-code/kin-network/blob/main/CONTRIBUTING.md),
then the instructions for the affected component. Record unavailable mandatory
context as a gap; never infer that no standards apply because none were loaded.

## Baseline first

Before building a sophisticated solution, find the most offensively crude
alternative that might work and test it as a baseline. Consider a text block,
lookup table, a few deterministic rules, manual selection or an existing tool.
Compare useful outcomes, failure modes, context burden and operating cost.
Added complexity must earn its place through evidence. The baseline remains
subject to the same permission, privacy and correctness requirements.

## Context and evidence

- Use a compact task-appropriate cockpit; load detail lazily. The experimental
  [text-mode index](tools/kin-introspection/COCKPIT-MODES.md) is a baseline,
  not a deployed global controller.
- Required standards and authority boundaries stay mandatory. Learned ranking
  may select optional context. A proposed context gateway must cover every
  actual provider path before claiming per-invocation enforcement.
- Preserve H0/H1, working services, and live configuration. Changes to this
  research tool do not authorize host deployment or new network endpoints.
- Keep real infrastructure identifiers, personal data, prompts and credentials
  out of Git. Use reviewed synthetic fixtures and bounded local observations.
- Distinguish measured computation, reported feedback and verified outcomes.
  Cockpit consumers should return frame-linked feedback; missing feedback
  remains unknown. Do not train from self-reports automatically.
- Source, tests and manifests belong in Git. A preview passing local tests is
  not a production release, a remote deployment or a verified event wake.
