# Kin Introspection: cockpit research preview

The preferred first cockpit is a small text catalog selected by the current
conversation. Read [COCKPIT-MODES.md](COCKPIT-MODES.md). It needs no additional
inference service. Required standards and current authority remain separate
from optional mode selection.

The Python program is a bounded research instrument for checking context
assembly, activation, local observation, lazy frames and consumer feedback.
It starts no network listener and has not been installed on the RTX host.
MCP tools and wake hints are adapter contracts, not deployed capabilities.

## Evidence so far

| Candidate | Structured cases | Separate language cases |
| --- | --- | --- |
| Deterministic Python rules | 10/10 | Not evaluated |
| 869-parameter neural fixture | 5/10 | Cannot read conversational text |
| Current conversation model choosing text blocks | 10/10 | 6/6 |
| Existing RTX Qwen3 8B, compact batch | 0/10 | 1/6 |
| Same RTX model, shorter language-only diagnostic | Not repeated | 4/6 |

These are small authored synthetic tests. Rules define the structured labels,
so their perfect score is a consistency check. The thread uses its existing
capable model and a compact catalog. It was tested in a separate fresh agent,
not in every real conversation. The neural model saw eight synthetic training
examples; nine test combinations were unseen, and one zero-input control was
seen. The LLM received explicit rules/demonstrations and different hardware.
The shorter diagnostic does not replace the first poor result.

Both actual RTX runs reported full model VRAM residency and about 46–48
generated tokens/second. Their 2048-token contexts and 128-token output caps
were bounded. Prompt-token usage/truncation is not exposed by the broker.
No new models or paid providers were used. Detailed public-safe measurements
are in [BENCHMARK-RESULTS.json](BENCHMARK-RESULTS.json); private job handles stay
outside the repository.

## Local tests

From the repository root, using CPython 3.12.16:

```bash
python3 -m unittest discover -s tools/kin-introspection -p 'test_*.py' -v
python3 scripts/verify_repository.py
```

All runtime modules use the Python standard library. The manifest and security
review describe the local boundary. The manual-only workflow is prepared;
clean CI and the runtime vulnerability review are not claimed to have passed.

## Interfaces

- `service.py`: bounded local JSONL requests over standard input/output.
- `IntrospectionService`: the shared programmatic API used by that service
  and `mcp_adapter.call_tool`. The default model is unvalidated; explicit
  `--synthetic-demo-model` trains only the built-in wiring examples.
- `inspect_log.py`: independent read-only JSONL inspection, including bounded
  follow mode while the producer is alive.
- `ContextCompiler.invoke`: assembles mandatory and selected context before
  each supplied provider callback. It does not intercept unrelated callers
  or ChatGPT's internal prompts.
- `render_frame`: small deterministic frames from registered, available,
  authorized controls and optional model/rule rankings. Detail is a reference
  loaded later, not a transcript embedded in the frame.
- `ConsumerLedger`: ties frame feedback to the exact frame and exposes
  outstanding feedback. Reports do not automatically train or execute.

### Run the synthetic service

Choose a new private local journal path in your own environment:

```bash
python3 tools/kin-introspection/service.py --internals --synthetic-demo-model --journal synthetic-observations.jsonl
```

Each line is a JSON object with `id` (integer), `method`, and `params`. Methods
are `status`, `observe`, `read`, `events`, and `feedback`. An observe request
contains `params.packet` conforming to
[`schemas/observation.schema.json`](schemas/observation.schema.json).
[`schemas/synthetic-observation.json`](schemas/synthetic-observation.json)
is a fixture, never a real conversation.

The default service accepts only synthetic-class packets. It does not ingest
private conversations or semantic embeddings. The packet has a 4096-byte
canonical JSON bound; the enclosing input line has an 8192-byte bound.
Sixteen allowlisted values become 48 numeric coordinates: values, known masks
and reported-source masks. Unknown therefore differs from measured zero.

In a second terminal, inspection is read-only and bounded:

```bash
python3 tools/kin-introspection/inspect_log.py synthetic-observations.jsonl --follow --timeout 30
```

The journal is opt-in, exclusively created, mode 0600 on the tested Linux
platform and fsynced. It is bounded, not automatically rotated or resumed.
Existing files are not overwritten. Failure or capacity exhaustion remains
observable while the bounded memory recorder continues.

## A generic event path

Detailed receipts live in the local log. `bus_events.py` produces a
CloudEvents-profile reference and a separate tiny wake hint. The receiver
reads after its own acknowledged cursor; a hint's high-water mark must not be
treated as an instruction to skip records. MCP is one possible adapter;
Kafka or another bus can be added without changing the domain meanings.

No callback secret, subscription, HTTP transport, schedule, remote authorization
or delivery retry loop is implemented here. The existing single-job wake
experiment remains a separate live acceptance gate.

## Next deployment boundary

Review the candidate through the existing engineering gates and use an
explicitly available authorized operator lane to integrate the selected
capability behind the existing Kin host adapter. Preserve the working tunnel
and H0/H1. Register only bounded authenticated operations; do not add generic
host execution. A service process, a callable tool, a delivered event and a
conversation wake each need separate evidence.

See [ARCHITECTURE.md](ARCHITECTURE.md),
[SECURITY-REVIEW.md](SECURITY-REVIEW.md), and
[VALIDATION.md](VALIDATION.md) for the research contract and remaining limits.
