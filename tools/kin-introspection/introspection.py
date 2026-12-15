"""Bind the reference model to typed observations and explicit caller reports.

This module never executes a suggested capability or trains from a report. Each
successful evaluation observes one forward pass; logging failures in the store's
optional disk sink remain visible in its status. Conversation state changes only
on evaluation or explicit reset, with no unobserved time-based expiration.
"""

from __future__ import annotations

import copy
import math
import re
import threading
import time
import uuid

from activation import HIDDEN_COUNT, activate


_CAPABILITY = re.compile(r"[a-z0-9][a-z0-9._-]{0,79}\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_TELEMETRY_IDENTIFIER = re.compile(r"[a-zA-Z0-9_.:-]{1,64}\Z")


def _conversation_id(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("conversation_id must be an opaque UUID")
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError) as error:
        raise ValueError("conversation_id must be an opaque UUID") from error
    if str(parsed) != value:
        raise ValueError("conversation_id must be a canonical lowercase UUID")
    return value


def _finite_vector(values: object, length: int, name: str) -> list[float]:
    if not isinstance(values, list) or len(values) != length:
        raise ValueError(f"invalid model {name}")
    if any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
        raise ValueError(f"invalid model {name}")
    return list(values)


class Introspector:
    """A bounded, local, advisory decision observer with per-conversation state."""

    def __init__(
        self,
        model,
        store,
        *,
        enter: float = 0.65,
        exit: float = 0.4,
        max_conversations: int = 64,
        internals: bool = False,
    ):
        if any(not callable(getattr(model, name, None)) for name in ("inspect", "inspect_features")):
            raise ValueError("model must provide inspect and inspect_features")
        labels = getattr(model, "labels", None)
        if not isinstance(labels, tuple) or not labels or len(labels) != len(set(labels)):
            raise ValueError("model must provide an immutable unique label tuple")
        if any(not callable(getattr(store, name, None)) for name in ("record", "snapshot", "status")):
            raise ValueError("store must provide record, snapshot and status")
        activate([0.0] * len(labels), (), enter, exit, label_space=labels)
        if type(max_conversations) is not int or not 1 <= max_conversations <= 10000:
            raise ValueError("invalid conversation capacity")
        if type(internals) is not bool:
            raise ValueError("internals must be a boolean")
        self._model = model
        self._labels = labels
        self._store = store
        self._enter = float(enter)
        self._exit = float(exit)
        self._max_conversations = max_conversations
        self._internals = internals
        self._states: dict[str, dict] = {}
        self._lock = threading.RLock()

    def _metadata(self, metadata: dict | None) -> dict:
        if metadata is None:
            return {}
        fields = {
            "representation", "packetBytes", "measuredCount", "reportedCount",
            "unknownCount", "trigger", "sequence", "observationId", "dataClass",
        }
        if type(metadata) is not dict or set(metadata) - fields:
            raise ValueError("input telemetry contains unsupported fields")
        result = {}
        for key, value in metadata.items():
            if key == "representation":
                if value != self._model.representation_id:
                    raise ValueError("input representation does not match model")
            elif key == "observationId":
                value = _conversation_id(value)
            elif key in ("trigger", "dataClass"):
                if not isinstance(value, str) or not _TELEMETRY_IDENTIFIER.fullmatch(value):
                    raise ValueError("input telemetry must use compact identifiers")
            elif type(value) is not int or not 0 <= value <= 2**53 - 1:
                raise ValueError("input telemetry count must be a nonnegative safe integer")
            result[key] = value
        return result

    def evaluate(self, text: str, conversation_id: str) -> dict:
        """Local lexical demonstration only. A transport must not expose this method."""
        return self._evaluate(text, conversation_id, feature_input=False, metadata=None)

    def evaluate_features(self, features, conversation_id: str, metadata: dict | None = None) -> dict:
        """Observe one pass over a caller-validated numeric representation."""
        return self._evaluate(features, conversation_id, feature_input=True, metadata=metadata)

    def _evaluate(self, value, conversation_id: str, *, feature_input: bool, metadata: dict | None) -> dict:
        """Record actual measurements before committing new conversation state."""
        conversation_id = _conversation_id(conversation_id)
        metadata = self._metadata(metadata)
        with self._lock:
            state = self._states.get(conversation_id)
            if state is None and len(self._states) >= self._max_conversations:
                raise ValueError("conversation capacity reached; explicitly reset a conversation")
            previous = list(state["active"]) if state is not None else []
            started = time.perf_counter()
            inspect = self._model.inspect_features if feature_input else self._model.inspect
            measured = inspect(value, internals=self._internals)
            duration_ms = (time.perf_counter() - started) * 1000.0
            # Copy an explicit allowlist, not arbitrary model-provided payloads.
            scores = _finite_vector(measured.get("scores"), len(self._labels), "scores")
            active = activate(scores, previous, self._enter, self._exit, label_space=self._labels)
            digest = measured.get("modelDigest")
            if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
                raise ValueError("invalid model digest")
            steps = measured.get("trainingSteps")
            if type(steps) is not int or steps < 0:
                raise ValueError("invalid model training counter")
            data = {
                "evidence": "measured",
                "source": "model-forward-pass",
                "modelDigest": digest,
                "trainingSteps": steps,
                "labels": list(self._labels),
                "representation": self._model.representation_id,
                "scores": scores,
                "scoresCalibrated": False,
                "previous": previous,
                "active": active,
                "enter": self._enter,
                "exit": self._exit,
                "thresholds": [
                    self._exit if label in previous else self._enter for label in self._labels
                ],
                "transitions": [
                    ("retained" if label in previous else "entered")
                    if label in active
                    else ("exited" if label in previous else "inactive")
                    for label in self._labels
                ],
                "stateOrigin": "continued" if state is not None else "new",
                "durationMs": duration_ms,
            }
            if metadata:
                data["inputTelemetry"] = metadata
                data["inputTelemetryEvidence"] = "caller-supplied"
            if self._internals:
                data["hidden"] = _finite_vector(measured.get("hidden"), HIDDEN_COUNT, "hidden")
                data["logits"] = _finite_vector(measured.get("logits"), len(self._labels), "logits")
            event = self._store.record(
                "activation.evaluated",
                data,
                conversation_id=conversation_id,
                parent_id=state["traceId"] if state is not None else None,
            )
            self._states[conversation_id] = {"active": list(active), "traceId": event["id"]}
            return {
                "scores": list(scores),
                "active": list(active),
                "traceId": event["id"],
                "modelDigest": digest,
                "evidence": "measured",
            }

    def _activation_parent(self, trace_id: str) -> dict:
        if not isinstance(trace_id, str):
            raise ValueError("trace_id must name a retained activation event")
        event = next((entry for entry in self._store.snapshot() if entry["id"] == trace_id), None)
        if event is None or event["kind"] != "activation.evaluated":
            raise ValueError("trace_id must name a retained activation event")
        return event

    def report_execution(self, trace_id: str, *, capability: str, status: str) -> dict:
        """Record a caller's report; this method performs no capability execution."""
        if not isinstance(capability, str) or not _CAPABILITY.fullmatch(capability):
            raise ValueError("capability must be a compact registered-style identifier")
        if status not in ("completed", "failed", "blocked", "skipped"):
            raise ValueError("invalid execution status")
        with self._lock:
            parent = self._activation_parent(trace_id)
            return self._store.record(
                "execution.reported",
                {
                    "evidence": "reported",
                    "source": "caller",
                    "capability": capability,
                    "status": status,
                },
                parent_id=trace_id,
                conversation_id=parent["conversationId"],
            )

    def report_outcome(self, trace_id: str, *, rating: str, source: str) -> dict:
        """Record attributed feedback without treating it as a verified benefit."""
        if rating not in ("useful", "unhelpful", "missed", "unknown"):
            raise ValueError("invalid outcome rating")
        if source not in ("user", "evaluator", "system"):
            raise ValueError("invalid outcome source")
        with self._lock:
            parent = self._activation_parent(trace_id)
            return self._store.record(
                "outcome.reported",
                {"evidence": "reported", "source": source, "rating": rating},
                parent_id=trace_id,
                conversation_id=parent["conversationId"],
            )

    def reset(self, conversation_id: str) -> dict:
        """Explicitly release one conversation slot and record the state change."""
        conversation_id = _conversation_id(conversation_id)
        with self._lock:
            state = self._states.get(conversation_id)
            event = self._store.record(
                "state.reset",
                {
                    "evidence": "measured",
                    "source": "introspector",
                    "existed": state is not None,
                    "previous": list(state["active"]) if state is not None else [],
                    "active": [],
                },
                parent_id=state["traceId"] if state is not None else None,
                conversation_id=conversation_id,
            )
            self._states.pop(conversation_id, None)
            return {"reset": state is not None, "traceId": event["id"]}

    def status(self) -> dict:
        with self._lock:
            return {
                "conversationCount": len(self._states),
                "maxConversations": self._max_conversations,
                "stateRetention": "until-explicit-reset-or-process-restart",
                "temporalDecay": False,
                "automaticTraining": False,
                "automaticExecution": False,
                "internals": self._internals,
                "trace": copy.deepcopy(self._store.status()),
            }
