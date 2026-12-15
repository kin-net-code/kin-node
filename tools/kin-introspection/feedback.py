"""Bounded research ledger for a cockpit consumer's feedback obligation.

Protocol completion expects feedback, but this ledger cannot make a consumer
obey or prove a frame was displayed. Missing feedback stays pending; it never
counts as success. Reports do not execute controls or automatically train models.
The trusted caller supplies a frame from cockpit.render_frame. Recorded evidence
contains its verified digest and identifiers, not titles or conversation text.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import re
from threading import RLock

from cockpit import SCHEMA
from packets import FACULTIES, canonical_json, opaque_id


_ID = re.compile(r"[a-z][a-z0-9._-]{0,63}\Z")
_RATINGS = ("useful", "unhelpful", "overloaded", "missing", "unknown")
_SOURCES = ("consumer", "user", "evaluator")


def _subset(values, allowed, name):
    if (type(values) is not list or len(values) > len(allowed)
            or any(type(value) is not str or value not in allowed for value in values)
            or len(values) != len(set(values))):
        raise ValueError("invalid " + name)
    return list(values)


class ConsumerLedger:
    def __init__(self, store, capacity=64):
        if not callable(getattr(store, "record", None)):
            raise ValueError("a trace store is required")
        if type(capacity) is not int or not 1 <= capacity <= 64:
            raise ValueError("feedback capacity must be 1 through 64")
        self._store, self._capacity = store, capacity
        self._pending = {}
        self._lock = RLock()

    def present(self, rendered, conversation_id):
        conversation_id = opaque_id(conversation_id)
        with self._lock:
            if len(self._pending) >= self._capacity:
                raise ValueError("feedback capacity reached; complete pending feedback")
            if type(rendered) is not dict or set(rendered) != {"frame", "audit"}:
                raise ValueError("expected a rendered cockpit frame")
            frame, audit = rendered["frame"], rendered["audit"]
            if (type(frame) is not dict or set(frame) != {"schema", "mandatoryContext", "scoresCalibrated", "controls"}
                    or frame["schema"] != SCHEMA or frame["mandatoryContext"] != "external"
                    or frame["scoresCalibrated"] is not False or type(audit) is not dict):
                raise ValueError("invalid cockpit frame")
            controls = frame["controls"]
            if type(controls) is not list or len(controls) > 16:
                raise ValueError("invalid cockpit controls")
            shown = []
            for control in controls:
                if (type(control) is not dict or type(control.get("id")) is not str
                        or not _ID.fullmatch(control["id"]) or control["id"] in shown):
                    raise ValueError("invalid rendered control identifier")
                shown.append(control["id"])
            encoded = canonical_json(frame)
            digest = hashlib.sha256(encoded).hexdigest()
            if (len(encoded) > 16384 or audit.get("frameDigest") != digest
                    or type(audit.get("frameBytes")) is not int or audit["frameBytes"] != len(encoded)):
                raise ValueError("cockpit frame does not match its digest and byte count")
            event = self._store.record("cockpit.rendered", {
                "frameDigest": digest, "controlIds": shown, "frameBytes": len(encoded),
                "source": "renderer", "evidence": "measured",
            }, conversation_id=conversation_id)
            self._pending[event["id"]] = {
                "frameDigest": digest, "shown": tuple(shown), "conversationId": conversation_id,
            }
            return {"frameId": event["id"], "frameDigest": digest,
                    "frame": deepcopy(frame), "feedbackDue": True}

    def feedback(self, frame_id, used_controls, missing_facets, rating, source):
        with self._lock:
            if type(frame_id) is not str or frame_id not in self._pending:
                raise ValueError("unknown frame or feedback already completed")
            pending = self._pending[frame_id]
            used = _subset(used_controls, pending["shown"], "used controls")
            missing = _subset(missing_facets, FACULTIES, "missing facets")
            if type(rating) is not str or rating not in _RATINGS or type(source) is not str or source not in _SOURCES:
                raise ValueError("invalid feedback rating or source")
            event = self._store.record("cockpit.feedback", {
                "frameDigest": pending["frameDigest"], "usedControls": used,
                "missingFacets": missing, "rating": rating, "source": source,
                "evidence": "reported",
            }, parent_id=frame_id, conversation_id=pending["conversationId"])
            del self._pending[frame_id]
            return {"feedbackId": event["id"], "frameId": frame_id,
                    "frameDigest": pending["frameDigest"], "feedbackDue": False, "evidence": "reported"}

    def pending(self):
        with self._lock:
            return [{"frameId": frame_id, "frameDigest": item["frameDigest"], "feedbackDue": True}
                    for frame_id, item in self._pending.items()]
