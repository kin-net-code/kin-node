# Topic activation laboratory

The original JavaScript generation-zero experiment is preserved here. The
reviewed Python introspection research candidate, standards manifest, plain
text cockpit baseline and comparison evidence now live at
[`tools/kin-introspection`](../../tools/kin-introspection/README.md).
The candidate remains a local preview; it is not a deployed cockpit service.

Experimental advisory multi-label network: 128 hashed lexical inputs, 16 tanh hidden units, 5 sigmoid outputs (2149 parameters). No semantic encoder yet. No production integration. Run `node test.mjs` offline. Synthetic training fit is not generalization evidence. Next: compare lexical rules and frozen embeddings on held-out conversation groups; measure precision/recall, latency, false activations and context cost. Add calibrated thresholds and explicit opt-in private data handling before real conversation ingestion. No raw conversations, credentials or live configuration in Git. Model outputs never grant permissions or execute actions. Keep this independent of Nursery and event delivery.

