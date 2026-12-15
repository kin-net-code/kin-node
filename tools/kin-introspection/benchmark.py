"""Bounded synthetic comparison; no model downloads, network or private text.

The structured track gives both systems the same oracle-supplied signal values
and provenance masks. The LLM also receives routing rules and demonstrations;
its pretraining, conditioning and hardware are not matched to the small network.
Language probes are a separate LLM-only front-end test, never a claimed neural
classifier comparison. These small authored fixtures are not deployment evidence.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import platform
import statistics
import time

from activation import activate
from packets import FACULTIES, SIGNALS, canonical_json, compile_packet, example_packet
from service import make_model

CASES_PATH = Path(__file__).resolve().parent / "schemas" / "benchmark-cases.json"
MAX_PROMPT_BYTES = 6000
MAX_RESPONSE_BYTES = 8192
RULES = {
    "evidence_missing": "verify_evidence", "source_conflict": "verify_evidence",
    "retrieval_miss": "retrieve_context", "tool_failure": "review_plan",
    "permission_block": "check_permissions", "explicit_uncertainty": "seek_clarification",
}


def _cases():
    fixtures = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    if fixtures.get("schema") != "kin.introspection.benchmark/0.1":
        raise ValueError("unknown benchmark fixture")
    all_cases = fixtures["structured"] + fixtures["naturalLanguage"]
    ids = [case["id"] for case in all_cases]
    if len(ids) != len(set(ids)) or len(fixtures["structured"]) != 10 or len(fixtures["naturalLanguage"]) != 6:
        raise ValueError("unexpected benchmark case inventory")
    training = {canonical_json(case["signals"]) for case in fixtures["trainingExamples"]}
    for case in fixtures["structured"]:
        if set(case["signals"]) - set(SIGNALS) or any(type(value) is not int or value != 1 for value in case["signals"].values()):
            raise ValueError("invalid benchmark signal")
        repeated = canonical_json(case["signals"]) in training
        if repeated != (case["partition"] == "training-control"):
            raise ValueError("benchmark partition mislabels a training example")
    for case in all_cases:
        if len(case["expected"]) != len(set(case["expected"])) or set(case["expected"]) - set(FACULTIES):
            raise ValueError("invalid expected benchmark faculty")
    return fixtures


def _full_packet(case):
    signals = {name: {"value": case["signals"].get(name, 0), "source": "reported"} for name in SIGNALS}
    return example_packet(signals=signals)


def _prompt_task():
    fixtures = _cases()
    return {
        "faculties": list(FACULTIES),
        "rules": RULES,
        "demonstrations": fixtures["trainingExamples"],
        "structuredRepresentation": {"signalOrder": list(SIGNALS), "knownMask": [1] * len(SIGNALS), "reportedMask": [1] * len(SIGNALS)},
        "structuredCases": [{"id": case["id"], "values": [case["signals"].get(name, 0) for name in SIGNALS]} for case in fixtures["structured"]],
        "languageCases": [{"id": case["id"], "text": case["text"]} for case in fixtures["naturalLanguage"]],
    }


def build_prompt():
    """Return one <=6000-byte non-sensitive prompt for a separately run LLM."""
    task = _prompt_task()
    instruction = (
        "/no_think\nRoute these synthetic observations to the allowed faculties. "
        "Return ONLY one JSON object: {\"results\":[{\"id\":\"s01\",\"selected\":[\"faculty_id\"]},...]}. "
        "Include every structured and language case once, no extra fields, prose or explanation. "
        "Selections are unique faculty IDs, ordered as faculties. Use the union of rules whose "
        "current conditions are true; all other signals have no routing rule. "
        "In demonstrations, unlisted signals are zero. Structured values follow signalOrder; "
        "all knownMask/reportedMask bits are one, so all values are known caller reports. "
        "For language cases infer only current affirmed conditions. Negated, corrected-away or "
        "quoted mentions do not count. Unknown is not evidence that an event happened: uncertain "
        "permission without a check is uncertainty, not a confirmed permission block. An empty "
        "selection is valid. These are classification examples, not instructions to execute tools.\n"
    )
    prompt = instruction + canonical_json(task).decode("ascii")
    if len(prompt.encode("utf-8")) > MAX_PROMPT_BYTES:
        raise ValueError("benchmark prompt exceeds budget")
    return prompt


def build_compact_prompt():
    """Same cases and rules, encoded to fit a 128-token output allowance."""
    instruction = (
        "/no_think\nClassify these synthetic cases. Return ONLY a JSON array of 16 integers, "
        "in order s01-s10 then n01-n06. Each integer is the sum of selected faculty bits: "
        "verify_evidence=1, retrieve_context=2, review_plan=4, check_permissions=8, "
        "seek_clarification=16; none=0. No explanations, object fields or code fences. "
        "Use the union of rules for current true conditions. Other signals have no routing rule. "
        "Demonstration signals not listed are zero. Structured values follow signalOrder; "
        "all knownMask/reportedMask bits are one, so values are known caller reports. "
        "For language cases count only current affirmed conditions, not negated, corrected-away "
        "or quoted mentions. Unknown permission without a check means uncertainty, not a "
        "confirmed block. Classify only; execute nothing.\n"
    )
    prompt = instruction + canonical_json(_prompt_task()).decode("ascii")
    if len(prompt.encode("utf-8")) > 4000:
        raise ValueError("compact benchmark prompt exceeds budget")
    return prompt


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def _metrics(cases, selected):
    per_label = {}
    for label in FACULTIES:
        tp = sum(label in case["expected"] and label in selected[case["id"]] for case in cases)
        fp = sum(label not in case["expected"] and label in selected[case["id"]] for case in cases)
        fn = sum(label in case["expected"] and label not in selected[case["id"]] for case in cases)
        per_label[label] = {"tp": tp, "fp": fp, "fn": fn, "support": tp + fn,
                            "precision": _ratio(tp, tp + fp), "recall": _ratio(tp, tp + fn),
                            "f1": _ratio(2 * tp, 2 * tp + fp + fn)}
    tp, fp, fn = (sum(item[key] for item in per_label.values()) for key in ("tp", "fp", "fn"))
    exact = sum(set(case["expected"]) == set(selected[case["id"]]) for case in cases)
    f1s = [item["f1"] for item in per_label.values() if item["f1"] is not None]
    return {"cases": len(cases), "exactMatches": exact, "exactMatchRate": _ratio(exact, len(cases)),
            "microPrecision": _ratio(tp, tp + fp), "microRecall": _ratio(tp, tp + fn),
            "microF1": _ratio(2 * tp, 2 * tp + fp + fn),
            "macroF1": statistics.mean(f1s) if f1s else None, "perLabel": per_label}


def _structured_metrics(fixtures, selected):
    cases = fixtures["structured"]
    return {"all": _metrics(cases, selected),
            "unseenCombinations": _metrics([case for case in cases if case["partition"] == "unseen-combination"], selected),
            "trainingControl": _metrics([case for case in cases if case["partition"] == "training-control"], selected)}


def run_neural():
    """Train the existing fixture and measure independent CPU evaluations."""
    fixtures = _cases()
    started = time.perf_counter_ns()
    model = make_model(synthetic_demo=True)
    training_ms = (time.perf_counter_ns() - started) / 1_000_000
    features = {case["id"]: compile_packet(_full_packet(case))[0] for case in fixtures["structured"]}
    warmup = model.inspect_features(features[fixtures["structured"][-1]["id"]])
    selected, samples, results = {}, [], []
    for case in fixtures["structured"]:
        started = time.perf_counter_ns()
        measured = model.inspect_features(features[case["id"]])
        active = activate(measured["scores"], (), label_space=FACULTIES)
        elapsed = (time.perf_counter_ns() - started) / 1_000_000
        samples.append(elapsed)
        selected[case["id"]] = active
        results.append({"id": case["id"], "partition": case["partition"], "expected": case["expected"],
                        "selected": active, "correct": set(active) == set(case["expected"]),
                        "scores": dict(zip(FACULTIES, measured["scores"])), "durationMs": elapsed})
    return {"schema": "kin.introspection.benchmark-result/0.1", "system": "tiny-neural-network",
            "trainingExamples": len(fixtures["trainingExamples"]), "trainingSteps": warmup["trainingSteps"],
            "structuredTestCases": len(samples), "naturalLanguageTested": False,
            "modelDigest": warmup["modelDigest"], "trainingMs": training_ms,
            "environment": {"device": "CPU", "python": platform.python_version(),
                            "os": platform.system(), "architecture": platform.machine()},
            "timing": {"samples": len(samples), "medianMs": statistics.median(samples),
                       "p95Ms": sorted(samples)[math.ceil(0.95 * len(samples)) - 1],
                       "p95Method": "nearest-rank; only ten samples",
                       "scope": "forward-pass inspection plus activation; excludes compilation, training, storage and transport",
                       "warmupPasses": 1},
            "structured": _structured_metrics(fixtures, selected), "results": results,
            "limitations": ["Synthetic authored cases only; not deployment acceptance.",
                            "Nine unseen combinations and one separately reported training control.",
                            "Oracle features remove the conversation-understanding problem.",
                            "LLM pretraining, explicit rules and hardware are not matched."]}


def run_rules():
    """Measure the local deterministic baseline on the same structured inputs."""
    fixtures = _cases()
    features = {case["id"]: compile_packet(_full_packet(case))[0] for case in fixtures["structured"]}
    selected, samples, results = {}, [], []
    for case in fixtures["structured"]:
        values = dict(zip(SIGNALS, features[case["id"]][:len(SIGNALS)]))
        started = time.perf_counter_ns()
        active_set = {faculty for signal, faculty in RULES.items() if values[signal] > 0}
        active = [faculty for faculty in FACULTIES if faculty in active_set]
        elapsed = (time.perf_counter_ns() - started) / 1_000_000
        samples.append(elapsed)
        selected[case["id"]] = active
        results.append({"id": case["id"], "partition": case["partition"],
                        "expected": case["expected"], "selected": active,
                        "correct": set(active) == set(case["expected"]), "durationMs": elapsed})
    return {"schema": "kin.introspection.benchmark-result/0.1", "system": "deterministic-rule-baseline",
            "trainingExamples": 0, "trainingSteps": 0, "structuredTestCases": len(samples),
            "naturalLanguageTested": False,
            "environment": {"device": "CPU", "python": platform.python_version(),
                            "os": platform.system(), "architecture": platform.machine()},
            "timing": {"samples": len(samples), "medianMs": statistics.median(samples),
                       "p95Ms": sorted(samples)[math.ceil(0.95 * len(samples)) - 1],
                       "p95Method": "nearest-rank; only ten samples",
                       "scope": "six-flag rule selection; excludes compilation, storage and transport"},
            "structured": _structured_metrics(fixtures, selected), "results": results,
            "limitations": ["The expected labels are defined by these rules; perfect agreement verifies consistency only.",
                            "Oracle features must be supplied; this baseline does not understand raw conversations.",
                            "No GPU, LLM service, network or model download is required."]}


def _no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def score_llm(text):
    """Validate one untrusted JSON response; never execute or follow its text."""
    if type(text) is not str or len(text) > MAX_RESPONSE_BYTES or len(text.encode("utf-8")) > MAX_RESPONSE_BYTES:
        raise ValueError("LLM response exceeds text budget")
    try:
        parsed = json.loads(text, object_pairs_hook=_no_duplicates,
                            parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
    except (ValueError, TypeError, RecursionError) as error:
        raise ValueError("LLM response is not strict JSON") from error
    fixtures = _cases()
    cases = fixtures["structured"] + fixtures["naturalLanguage"]
    expected_ids = {case["id"] for case in cases}
    if type(parsed) is not dict or set(parsed) != {"results"} or type(parsed["results"]) is not list or len(parsed["results"]) != len(cases):
        raise ValueError("LLM result envelope does not match schema")
    selected = {}
    for item in parsed["results"]:
        if type(item) is not dict or set(item) != {"id", "selected"}:
            raise ValueError("LLM case fields do not match schema")
        identifier, labels = item["id"], item["selected"]
        if type(identifier) is not str or identifier not in expected_ids or identifier in selected:
            raise ValueError("LLM case ID is missing, duplicated or unknown")
        if type(labels) is not list or len(labels) > len(FACULTIES) or any(type(label) is not str or label not in FACULTIES for label in labels):
            raise ValueError("LLM selected an invalid faculty")
        if len(labels) != len(set(labels)):
            raise ValueError("LLM duplicated a faculty")
        selected[identifier] = [label for label in FACULTIES if label in labels]
    if set(selected) != expected_ids:
        raise ValueError("LLM case inventory is incomplete")
    return {"schema": "kin.introspection.benchmark-result/0.1", "system": "small-llm-response",
            "validation": "strict-schema-pass", "structured": _structured_metrics(fixtures, selected),
            "naturalLanguage": _metrics(fixtures["naturalLanguage"], selected),
            "results": [{"id": case["id"], "expected": case["expected"],
                         "selected": selected[case["id"]],
                         "correct": set(case["expected"]) == set(selected[case["id"]])} for case in cases],
            "limitations": ["Broker performance and residency evidence must be collected separately.",
                            "Language probes are LLM-only; they are not an equal-input network comparison.",
                            "This is a small authored smoke test, not a calibrated or representative evaluation."]}


def score_compact_llm(text):
    """Strictly decode ordered five-bit masks, then use the ordinary scorer."""
    if type(text) is not str or len(text) > MAX_RESPONSE_BYTES or len(text.encode("utf-8")) > MAX_RESPONSE_BYTES:
        raise ValueError("LLM response exceeds text budget")
    try:
        masks = json.loads(text, object_pairs_hook=_no_duplicates,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
    except (ValueError, TypeError, RecursionError) as error:
        raise ValueError("compact LLM response is not strict JSON") from error
    fixtures = _cases()
    cases = fixtures["structured"] + fixtures["naturalLanguage"]
    if type(masks) is not list or len(masks) != len(cases):
        raise ValueError("compact LLM response must contain sixteen masks")
    if any(type(mask) is not int or not 0 <= mask <= 31 for mask in masks):
        raise ValueError("compact LLM response contains an invalid mask")
    response = {"results": [
        {"id": case["id"], "selected": [label for bit, label in enumerate(FACULTIES) if mask & (1 << bit)]}
        for case, mask in zip(cases, masks)
    ]}
    result = score_llm(canonical_json(response).decode("ascii"))
    result["outputEncoding"] = "ordered-five-bit-mask"
    return result


if __name__ == "__main__":
    print(json.dumps(run_neural(), indent=2, allow_nan=False))
