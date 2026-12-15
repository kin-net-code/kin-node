"""Transport-neutral Kin receipts and tiny wake hints. No sending or credentials.

The detailed trace lives in its authorized log. CloudEvents carries a receipt
reference, independent of whether delivery later uses files, a broker or MCP.
"""
from __future__ import annotations

from datetime import datetime
from packets import canonical_json, opaque_id

SOURCE = "urn:kin:introspection"
EVENT_TYPE = "kin.introspection.receipt.available.v1"
WAKE_TYPE = "kin.bus.ready.v1"


def _timestamp(value):
    if type(value) is not str or not 20 <= len(value) <= 40 or "T" not in value:
        raise ValueError("timestamp must be an ISO time with timezone")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("invalid timestamp") from None
    if parsed.tzinfo is None:
        raise ValueError("timestamp requires a timezone")
    return value


def _receipt_id(value, run_id, sequence):
    if type(value) is not str or value != f"{run_id}:{sequence}":
        raise ValueError("invalid receipt ID")


def receipt_event(receipt):
    """Reference-only CloudEvents 1.0 profile; full evidence stays in the log."""
    run_id = opaque_id(receipt["runId"])
    seq = receipt["seq"]
    if type(seq) is not int or not 1 <= seq <= 2**53 - 1:
        raise ValueError("invalid sequence")
    _receipt_id(receipt["id"], run_id, seq)
    if receipt["kind"] not in {"activation.evaluated", "execution.reported", "outcome.reported", "state.reset", "cockpit.rendered", "cockpit.feedback"}:
        raise ValueError("invalid receipt kind")
    event = {
        "specversion": "1.0", "id": receipt["id"], "source": SOURCE,
        "type": EVENT_TYPE, "subject": run_id, "time": _timestamp(receipt["time"]),
        "datacontenttype": "application/json",
        "dataschema": "urn:kin:schema:introspection-receipt-reference:0.1",
        "data": {"mailboxId": run_id, "cursor": seq, "receiptId": receipt["id"], "kind": receipt["kind"]},
    }
    if len(canonical_json(event)) > 1024:
        raise ValueError("receipt envelope exceeds budget")
    return event


def wake_hint(receipt):
    """A wake is an advisory pointer, never an execution instruction.

    The receiver reads after its own last acknowledged cursor, not after this
    high-water mark. This avoids skipping evidence when hints are coalesced.
    """
    event = receipt_event(receipt)
    return {
        "specversion": "1.0", "id": "wake:" + event["id"], "source": SOURCE,
        "type": WAKE_TYPE, "subject": event["subject"], "time": event["time"],
        "datacontenttype": "application/json",
        "data": {"mailboxId": event["subject"], "availableThrough": receipt["seq"]},
    }


def as_mcp_event(hint):
    """Format a tested adapter payload. Does not subscribe, sign, or deliver."""
    if hint.get("type") != WAKE_TYPE or hint.get("specversion") != "1.0" or hint.get("source") != SOURCE:
        raise ValueError("unsupported wake event")
    data = hint.get("data")
    if type(data) is not dict or set(data) != {"mailboxId", "availableThrough"}:
        raise ValueError("invalid wake payload")
    opaque_id(data["mailboxId"])
    cursor = data["availableThrough"]
    if type(cursor) is not int or not 1 <= cursor <= 2**53 - 1:
        raise ValueError("invalid wake cursor")
    if hint.get("id") != f"wake:{data['mailboxId']}:{cursor}":
        raise ValueError("wake identity does not match cursor")
    body = {"eventId": hint["id"], "name": WAKE_TYPE, "timestamp": _timestamp(hint["time"]), "data": dict(data), "cursor": None}
    if len(canonical_json(body)) > 512:
        raise ValueError("wake exceeds byte budget")
    return body
