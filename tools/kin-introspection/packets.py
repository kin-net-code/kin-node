"""Small, explicit introspection inputs; no transcript or embedding transport.

Values are source claims, not authenticated truth. A caller must enforce who may
send data and which source assertions it accepts. This is minimization, not
anonymization: even these derived signals can be sensitive.
"""
from __future__ import annotations

import json
import math
import uuid

SCHEMA = "kin.introspection.input/0.1"
REPRESENTATION = "kin.introspection.signals/0.1"
MAX_PACKET_BYTES = 4096
SIGNALS = (
    "user_correction", "explicit_uncertainty", "evidence_missing", "source_conflict",
    "tool_failure", "repeated_failure", "context_switch", "retrieval_miss",
    "plan_changed", "permission_block", "unsupported_action", "pending_dependency",
    "context_pressure", "budget_pressure", "unassessed_outcome", "explicit_review_request",
)
FACULTIES = ("verify_evidence", "retrieve_context", "review_plan", "check_permissions", "seek_clarification")
TRIGGERS = frozenset({"turn", "tool_result", "correction", "manual", "pulse"})
DATA_CLASSES = frozenset({"synthetic", "private-derived"})
FIELDS = frozenset({"schema", "purpose", "conversationId", "observationId", "sequence", "trigger", "dataClass", "signals"})


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def opaque_id(value):
    if type(value) is not str or len(value) != 36:
        raise ValueError("an opaque UUID is required")
    try:
        if str(uuid.UUID(value)) != value:
            raise ValueError("noncanonical ID")
    except ValueError:
        raise ValueError("an opaque UUID is required") from None
    return value


def compile_packet(packet, *, allow_private=False):
    """Validate an allowlisted packet and compile values/known/reported masks.

    No lossy clipping or inferred missing values. Unknown differs from measured
    zero. The sequence is per conversation and is checked for replay by service.
    """
    if type(packet) is not dict or set(packet) != FIELDS:
        raise ValueError("packet fields do not match the schema")
    if packet["schema"] != SCHEMA or packet["purpose"] != "introspection-routing":
        raise ValueError("unknown schema or purpose")
    opaque_id(packet["conversationId"])
    opaque_id(packet["observationId"])
    seq = packet["sequence"]
    if type(seq) is not int or not 0 <= seq <= 2**53 - 1:
        raise ValueError("invalid conversation sequence")
    if type(packet["trigger"]) is not str or packet["trigger"] not in TRIGGERS:
        raise ValueError("invalid trigger")
    if type(packet["dataClass"]) is not str or packet["dataClass"] not in DATA_CLASSES:
        raise ValueError("invalid data class")
    if packet["dataClass"] != "synthetic" and not allow_private:
        raise ValueError("private derived inputs are disabled for this run")
    signals = packet["signals"]
    if type(signals) is not dict or not set(signals) <= set(SIGNALS):
        raise ValueError("unknown signal")
    values, known, reported = [], [], []
    counts = {"measured": 0, "reported": 0, "unknown": 0}
    for name in SIGNALS:
        item = signals.get(name, {"value": None, "source": "unknown"})
        if type(item) is not dict or set(item) != {"value", "source"}:
            raise ValueError("invalid signal fields")
        value, source = item["value"], item["source"]
        if type(source) is not str or source not in counts:
            raise ValueError("invalid signal provenance")
        if source == "unknown":
            if value is not None:
                raise ValueError("unknown signals require null")
            values.append(0.0)
            known.append(0.0)
            reported.append(0.0)
        else:
            if type(value) not in (int, float) or not 0 <= value <= 1 or not math.isfinite(value):
                raise ValueError("known signals require finite values in [0,1]")
            values.append(float(value))
            known.append(1.0)
            reported.append(float(source == "reported"))
        counts[source] += 1
    encoded = canonical_json(packet)
    if len(encoded) > MAX_PACKET_BYTES:
        raise ValueError("packet exceeds byte budget")
    metadata = {
        "representation": REPRESENTATION,
        "packetBytes": len(encoded),
        "measuredCount": counts["measured"],
        "reportedCount": counts["reported"],
        "unknownCount": counts["unknown"],
        **{key: packet[key] for key in ("trigger", "sequence", "observationId", "dataClass")},
    }
    return values + known + reported, metadata


def example_packet(*, conversation_id=None, sequence=0, signals=None, trigger="manual"):
    """Synthetic fixture only. Values are not derived from the user's chat."""
    return {
        "schema": SCHEMA, "purpose": "introspection-routing",
        "conversationId": conversation_id or str(uuid.uuid4()),
        "observationId": str(uuid.uuid4()), "sequence": sequence,
        "trigger": trigger, "dataClass": "synthetic",
        "signals": {"evidence_missing": {"value": 1, "source": "reported"}} if signals is None else signals,
    }
