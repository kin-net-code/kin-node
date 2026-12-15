"""Single-owner, local JSONL service. No sockets, scheduling or automatic actions.

An authenticated host adapter may wrap this service. stdio itself provides no
multi-user authorization, webhook subscriptions, or passive ChatGPT access.
"""
from __future__ import annotations

import argparse
from collections import OrderedDict
import copy
import hashlib
import json
import sys
from threading import RLock

from activation import ActivationModel
from introspection import Introspector
from packets import FACULTIES, REPRESENTATION, SIGNALS, canonical_json, compile_packet, example_packet
from trace_store import TraceStore
from bus_events import receipt_event, wake_hint

MAX_REQUEST_BYTES = 8192


def make_model(*, synthetic_demo=False):
    """A reproducible wiring fixture, not evidence of useful metacognition."""
    model = ActivationModel(input_dim=48, labels=FACULTIES, representation_id=REPRESENTATION)
    if synthetic_demo:
        # Deliberately simple hand-labelled synthetic examples. No chat-derived
        # data and no holdout claim; these only exercise the full service path.
        scenarios = [
            ({"evidence_missing": 1}, ["verify_evidence"]),
            ({"source_conflict": 1}, ["verify_evidence"]),
            ({"retrieval_miss": 1}, ["retrieve_context"]),
            ({"tool_failure": 1}, ["review_plan"]),
            ({"permission_block": 1}, ["check_permissions"]),
            ({"explicit_uncertainty": 1}, ["seek_clarification"]),
            ({"evidence_missing": 1, "tool_failure": 1}, ["verify_evidence", "review_plan"]),
            ({}, []),
        ]
        examples = []
        for signals, labels in scenarios:
            packet = example_packet(signals={name: {"value": signals.get(name, 0), "source": "reported"} for name in SIGNALS})
            features, _ = compile_packet(packet)
            examples.append((features, labels))
        for _ in range(300):
            for features, labels in examples:
                model.train_features(features, labels)
    return model


class IntrospectionService:
    def __init__(self, *, store=None, model=None, internals=False,
                 allow_private=False, synthetic_demo=False, cache_capacity=256):
        if type(cache_capacity) is not int or not 1 <= cache_capacity <= 10000:
            raise ValueError("invalid cache capacity")
        self.store = store if store is not None else TraceStore()
        self.model = model if model is not None else make_model(synthetic_demo=synthetic_demo)
        if self.model.input_dim != 48 or self.model.labels != FACULTIES or self.model.representation_id != REPRESENTATION:
            raise ValueError("model does not accept the packet representation")
        self.inspector = Introspector(self.model, self.store, internals=internals)
        self._allow_private = allow_private
        self._cache_capacity = cache_capacity
        self._cache = OrderedDict()
        self._last_sequence = {}
        self._lock = RLock()
        self._model_status = "synthetic-demo" if synthetic_demo else "unvalidated"

    def status(self):
        return {
            "representation": REPRESENTATION,
            "inputDimensions": 48,
            "modelStatus": self._model_status,
            "privateDerivedAllowed": self._allow_private,
            "schedulerInstalled": False,
            "networkDeliveryInstalled": False,
            "store": self.store.status(),
        }

    def observe(self, packet):
        features, metadata = compile_packet(packet, allow_private=self._allow_private)
        digest = hashlib.sha256(canonical_json(packet)).hexdigest()
        key = (packet["conversationId"], packet["observationId"])
        with self._lock:
            if key in self._cache:
                old_digest, result = self._cache[key]
                if digest != old_digest:
                    raise ValueError("observation identity reused with different data")
                replay = copy.deepcopy(result)
                replay["duplicate"] = True
                return replay
            last = self._last_sequence.get(packet["conversationId"], -1)
            if packet["sequence"] <= last:
                raise ValueError("stale or replayed conversation sequence")
            result = self.inspector.evaluate_features(features, packet["conversationId"], metadata)
            receipt = next(item for item in self.store.snapshot() if item["id"] == result["traceId"])
            result.update({
                "mailboxId": receipt["runId"], "cursor": receipt["seq"],
                "duplicate": False, "modelStatus": self._model_status,
                "event": receipt_event(receipt),
            })
            # This hint is data for a future delivery policy. It is not sent.
            transitions = receipt["data"]["transitions"]
            result["wakeCandidate"] = wake_hint(receipt) if any(t in ("entered", "exited") for t in transitions) else None
            self._last_sequence[packet["conversationId"]] = packet["sequence"]
            self._cache[key] = (digest, copy.deepcopy(result))
            if len(self._cache) > self._cache_capacity:
                self._cache.popitem(last=False)
            return result

    def read(self, *, mailbox_id, after=0, limit=4, references_only=False):
        status = self.store.status()
        if mailbox_id != status["runId"]:
            raise ValueError("mailbox generation changed or is unavailable")
        if type(limit) is not int or not 1 <= limit <= 8:
            raise ValueError("read limit must be 1 through 8")
        result = self.store.since(after)
        records = result["records"][:limit]
        next_cursor = records[-1]["seq"] if records else after
        return {
            "mailboxId": mailbox_id,
            "nextCursor": next_cursor, "availableThrough": result["cursor"],
            "gap": result["gap"], "hasMore": len(result["records"]) > len(records),
            "records": [receipt_event(record) for record in records] if references_only else records,
        }

    def handle(self, method, params):
        if type(params) is not dict:
            raise ValueError("parameters must be an object")
        if method == "observe" and set(params) == {"packet"}:
            return self.observe(params["packet"])
        if method in ("read", "events") and set(params) <= {"mailboxId", "after", "limit"} and "mailboxId" in params:
            return self.read(mailbox_id=params["mailboxId"], after=params.get("after", 0), limit=params.get("limit", 4), references_only=method == "events")
        if method == "status" and not params:
            return self.status()
        if method == "feedback" and set(params) == {"traceId", "rating", "source"}:
            with self._lock:
                return self.inspector.report_outcome(params["traceId"], rating=params["rating"], source=params["source"])
        raise ValueError("unsupported method or fields")


def _no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def decode_request(raw):
    if len(raw) > MAX_REQUEST_BYTES:
        raise ValueError("request exceeds byte budget")
    request = json.loads(raw, object_pairs_hook=_no_duplicates, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
    if type(request) is not dict or set(request) != {"id", "method", "params"}:
        raise ValueError("invalid request envelope")
    if type(request["id"]) is not int or not 0 <= request["id"] <= 2**53 - 1:
        raise ValueError("invalid request ID")
    if type(request["method"]) is not str:
        raise ValueError("invalid request method")
    return request


def serve(service, incoming, outgoing):
    """Read bounded JSON lines; oversized frames terminate the session safely."""
    while True:
        line = incoming.readline(MAX_REQUEST_BYTES + 1)
        if not line:
            return
        if len(line) > MAX_REQUEST_BYTES:
            outgoing.write(canonical_json({"id": None, "error": "request_too_large"}) + b"\n")
            outgoing.flush()
            return
        request_id = None
        try:
            request = decode_request(line)
            request_id = request["id"]
            result = service.handle(request["method"], request["params"])
            response = {"id": request_id, "result": result}
        except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
            # Do not echo arbitrary input or exception messages into the log.
            response = {"id": request_id, "error": "invalid_request"}
        outgoing.write(canonical_json(response) + b"\n")
        outgoing.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journal", help="new private JSONL file; existing files are never overwritten")
    parser.add_argument("--internals", action="store_true", help="retain numeric hidden units and logits")
    parser.add_argument("--synthetic-demo-model", action="store_true", help="train only built-in synthetic wiring examples")
    args = parser.parse_args()
    with TraceStore(journal_path=args.journal) as store:
        service = IntrospectionService(store=store, internals=args.internals, synthetic_demo=args.synthetic_demo_model)
        serve(service, sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
