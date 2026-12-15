# High priority ongoing research: introspection and metacognition

Owner direction: cultivate introspection as an ongoing high-priority project, informed by disciplined human self-observation and cognitive techniques. Prioritize evidence over self-narrative. This is not a claim of consciousness or access to hidden model reasoning.

## First increment
Observe topic activation using bounded, versioned traces of scores, thresholds, transitions and time. Expose snapshots and cursor-based reads to a future authorized local inspection UI. No raw conversations, credentials, hidden reasoning, or personal data in public Git. Use private opt-in retention, explicit access controls and deletion policies for future live traces. Do not enable an external listener by default.

## Research agenda
- Trace observable decisions, context recruitment, tool use, outcomes, uncertainty and missed opportunities.
- Distinguish direct measurements, inferred explanations, and unknowns.
- Compare self-assessments with independent observations; test calibration and intervention outcomes.
- Track useful and harmful cognitive habits and changes over time; use reviewed feedback rather than autonomous unconstrained self-modification.
- Make inspection read-only by default; trace collection must not grant authority or block core work.
- Develop a live cockpit with causal event correlation and bounded resource use.
- Periodically review introspection quality, coverage, privacy and cost. High priority does not supersede immediate human welfare or existing safety boundaries.

The original observer here remains an in-memory prototype. The new bounded
Python research increment in [`tools/kin-introspection`](../../tools/kin-introspection/README.md)
adds model-bound measurements, optional local JSONL, independent live local
inspection, context manifests, lazy frames and attributed consumer feedback.
Read its current validation record before making operational claims. Host
deployment, remote authorization and actual event-triggered wake remain
separate acceptance conditions.

