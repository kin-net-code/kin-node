# Validation record: Kin Introspection 0.1.0

**Status: preview; no host deployment or live MCP wake acceptance.** The source is undergoing a bounded local implementation and review. This file distinguishes evidence already reported from checks still required.

| Check | Recorded state |
| --- | --- |
| Interpreter | CPython 3.12.16, Linux, x86_64 observed locally. No RTX measurement is implied. |
| WSL target | Preview target using the Linux runtime boundary; no separate WSL run is asserted by this record. |
| Earlier local unit run | 59 tests passed before the context gateway, cockpit renderer and feedback ledger were added. |
| Final local unit run | 85 tests passed locally, zero failures/errors/skips, using the command below. Includes a separate inspector process reading two receipts while the producer remains alive. |
| Local synthetic measurements | See `LOCAL-MEASUREMENTS.json`. They concern local CPU execution and synthetic fixtures only. |
| Registry/manifest validation | Manifest validated against the actual upstream Draft 2020-12 schema; registry fields agree. The upstream gate also passed on the staged candidate export. This does not attest untouched canonical history or all host files. |
| Full canonical-repository privacy scan | NOT RUN in this record. A staged export or a narrow scan cannot substitute for the canonical full repository. |
| Shared API behavior | JSONL service and tool-contract adapter delegate to the local service API. The final adapter and independent live-inspector tests passed; no remote interface is installed. |
| Runtime/dependency vulnerability audit | NOT RUN. Zero third-party runtime requirements does not exempt CPython or build actions from review. |
| Clean CI build | NOT RUN. Workflow is manual-only and has not been executed for this increment. |
| Source package reproducibility/checksum/inventory | Seven isolated synthetic packaging checks passed: source allowlist, interpreter pin, repeatable archive bytes/source hashes, repeatable sanitized sidecars, overwrite refusal, symlink refusal, and manual-only pinned workflow configuration. Final-source packaging remains to be recorded. |
| RTX-host deployment | NOT PERFORMED for this introspection service. Existing inference acceptance is a separate capability. |
| Live event delivery/subscription/wake | NOT PERFORMED. Local envelopes and wake hints are not delivery evidence. |

## Selector evidence

`BENCHMARK-RESULTS.json` preserves the small synthetic comparison, including
the unfavorable results. Rules: 10/10 structured consistency cases. A fresh
conversation model selecting plain text blocks: 10/10 structured and 6/6
language cases. The tiny trained network: 5/10 structured. Existing RTX Qwen3
8B: 0/10 structured and 1/6 language cases in the compact batch; a separate
shorter language-only diagnostic got 4/6. Both RTX receipts confirmed full
VRAM residency. This is an optional existing inference test, not deployment
of this Python tool, and not a controlled broad model-capability comparison.

Two independent source reviewers identified an oversized-integer service
crash, a latest-receipt race, an unchecked timestamp field, and FIFO/tail bounds.
They were corrected with targeted regression tests before this candidate.
The privacy gate also caught a synthetic email-like test literal; the fixture
now constructs that synthetic value from fragments as required by the standard.

## Local verification commands

Run from the repository root using the pinned interpreter:

```bash
python -m unittest discover -s tools/kin-introspection -p 'test_*.py' -v
python scripts/verify_repository.py
python tools/kin-introspection/build_release.py
```

The builder without `--commit` produces an explicitly uncommitted preview candidate. A clean checkout of a reviewed commit supplies its full SHA through `--commit`. The archive embeds hashes of the exact included source bytes and a commit assertion; independent checkout/review establishes that assertion. Output files are created exclusively and are never overwritten. Use a new output directory for a repeated build.

The manual workflow performs the repository gate, unit tests, packaging, and artifact upload. It does not perform the currently unimplemented runtime vulnerability audit and must not be reported as a complete release gate even if its steps succeed. Private journals and live conversation data do not belong in the repository or source archive.
