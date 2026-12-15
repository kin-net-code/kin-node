"""Bounded, read-only inspection receipts with an optional private JSONL journal.

This module starts no listener and stores no conversation text by design. The
forbidden-key check is a second line of defence, not a substitute for a typed
caller: labels and other diagnostic metadata may themselves be sensitive.

Journal writes are opt-in, exclusive-create, mode 0600 and fsynced. A journal
failure or byte limit disables further disk writes without losing in-memory
inspection. The caller can inspect the failure and unconfirmed-write count.
An interrupted write may leave a final partial line; readers must reject it.
"""

from __future__ import annotations

from collections import deque
from copy import deepcopy
from datetime import datetime, timezone
import errno
import json
import math
import os
import re
from threading import RLock
import uuid


SCHEMA = "kin.introspection/0.1"
KINDS = frozenset({
    "activation.evaluated", "execution.reported", "outcome.reported", "state.reset",
    "cockpit.rendered", "cockpit.feedback"
})
MAX_CAPACITY = 10_000
MAX_JOURNAL_BYTES = 16 * 1024 * 1024
MAX_PAYLOAD_BYTES = 32 * 1024
MAX_RECORD_BYTES = 64 * 1024
MAX_JSON_NODES = 4096
MAX_JSON_DEPTH = 8
MAX_SAFE_INTEGER = 2**53 - 1
_FORBIDDEN_KEYS = frozenset({
    "text", "rawtext", "prompt", "transcript", "messages", "credentials",
    "credential", "token", "accesstoken", "password", "secret", "authorization",
    "apikey",
})


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _bounded_int(value, minimum, maximum, name):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"invalid {name}")
    return value


def _uuid(value, name):
    if type(value) is not str or len(value) != 36:
        raise ValueError(f"invalid {name}")
    try:
        canonical = str(uuid.UUID(value))
    except ValueError:
        raise ValueError(f"invalid {name}") from None
    if canonical != value.lower():
        raise ValueError(f"invalid {name}")
    return canonical


def _timestamp(value):
    if type(value) is not str or not 20 <= len(value) <= 40:
        raise ValueError("invalid trace timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("invalid trace timestamp") from None
    if parsed.tzinfo is None or "T" not in value:
        raise ValueError("trace timestamp requires a timezone")
    return value


def _validated_payload(data):
    """Copy finite, bounded plain JSON without invoking user object methods."""
    if type(data) is not dict:
        raise ValueError("trace payload must be a plain JSON object")
    nodes = 0
    estimated_bytes = 0
    ancestors = set()

    def consume(amount):
        nonlocal estimated_bytes
        estimated_bytes += amount
        if estimated_bytes > MAX_PAYLOAD_BYTES:
            raise ValueError("trace payload exceeds byte limit")

    def visit(value, depth):
        nonlocal nodes
        nodes += 1
        if nodes > MAX_JSON_NODES or depth > MAX_JSON_DEPTH:
            raise ValueError("trace payload exceeds structural limit")
        kind = type(value)
        if value is None or kind is bool:
            consume(5)
            return value
        if kind is int:
            if not -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER:
                raise ValueError("trace integer is not JSON interoperable")
            consume(24)
            return value
        if kind is float:
            if not math.isfinite(value):
                raise ValueError("trace numbers must be finite")
            consume(24)
            return value
        if kind is str:
            size = len(value.encode("utf-8"))
            if size > 4096:
                raise ValueError("trace string exceeds limit")
            consume(size + 2)
            return value
        if kind not in (list, dict):
            raise ValueError("trace payload must contain only plain JSON")
        if id(value) in ancestors:
            raise ValueError("trace payload contains a cycle")
        if len(value) > MAX_JSON_NODES:
            raise ValueError("trace container exceeds limit")
        ancestors.add(id(value))
        consume(2 + len(value))
        try:
            if kind is list:
                return [visit(item, depth + 1) for item in value]
            result = {}
            for key, item in value.items():
                if type(key) is not str or not 1 <= len(key) <= 80:
                    raise ValueError("invalid trace payload key")
                canonical_key = re.sub(r"[^a-z0-9]", "", key.lower())
                if canonical_key in _FORBIDDEN_KEYS:
                    raise ValueError("raw text or credential field is forbidden")
                consume(len(key.encode("utf-8")) + 3)
                result[key] = visit(item, depth + 1)
            return result
        finally:
            ancestors.remove(id(value))

    result = visit(data, 0)
    encoded = json.dumps(result, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    if len(encoded.encode("ascii")) > MAX_PAYLOAD_BYTES:
        raise ValueError("trace payload exceeds byte limit")
    return result


def _error_code(error, fallback):
    # File paths and raw OS messages are intentionally absent from status.
    return errno.errorcode.get(getattr(error, "errno", None), fallback)


class TraceStore:
    """One process/run's bounded receipts. A new run uses a new journal file.

    ``droppedDisk`` counts records whose requested journal persistence was not
    confirmed (including a write followed by a failed fsync). It does not prove
    those bytes are absent. No automatic I/O retry is attempted.
    """

    def __init__(self, *, capacity=256, run_id=None, clock=None,
                 journal_path=None, max_journal_bytes=1024 * 1024):
        self._capacity = _bounded_int(capacity, 1, MAX_CAPACITY, "capacity")
        self._run_id = _uuid(str(uuid.uuid4()) if run_id is None else run_id, "run ID")
        self._clock = _utc_now if clock is None else clock
        if not callable(self._clock):
            raise ValueError("clock must be callable")
        self._journal_limit = _bounded_int(
            max_journal_bytes, 1, MAX_JOURNAL_BYTES, "journal byte budget")
        if journal_path is not None:
            journal_path = os.fspath(journal_path)
            if type(journal_path) is not str or not journal_path or "\x00" in journal_path:
                raise ValueError("invalid journal path")
        self._lock = RLock()
        self._records = deque(maxlen=self._capacity)
        self._seq = 0
        self._dropped_ring = 0
        self._dropped_disk = 0
        self._closed = False
        self._journal_enabled = journal_path is not None
        self._journal_error = None
        self._journal_bytes = 0
        self._journal_records = 0
        self._fd = None
        if self._journal_enabled:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
            try:
                self._fd = os.open(journal_path, flags, 0o600)
                os.fchmod(self._fd, 0o600)
                os.fsync(self._fd)
            except OSError as error:
                self._stop_journal(_error_code(error, "JOURNAL_OPEN_FAILED"))

    def _stop_journal(self, reason):
        if self._journal_error is None:
            self._journal_error = reason
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None

    def _append_journal(self, line):
        if not self._journal_enabled:
            return
        if self._fd is None:
            self._dropped_disk += 1
            return
        if self._journal_bytes + len(line) > self._journal_limit:
            self._stop_journal("JOURNAL_LIMIT")
            self._dropped_disk += 1
            return
        try:
            offset = 0
            while offset < len(line):
                written = os.write(self._fd, line[offset:])
                if written <= 0:
                    raise OSError(errno.EIO, "journal made no write progress")
                offset += written
                self._journal_bytes += written
            os.fsync(self._fd)
            self._journal_records += 1
        except OSError as error:
            self._stop_journal(_error_code(error, "JOURNAL_WRITE_FAILED"))
            self._dropped_disk += 1

    def record(self, kind, data, *, parent_id=None, conversation_id=None):
        with self._lock:
            if self._closed:
                raise RuntimeError("trace store is closed")
            if type(kind) is not str or kind not in KINDS:
                raise ValueError("unknown trace event kind")
            if conversation_id is not None:
                conversation_id = _uuid(conversation_id, "conversation ID")
            if parent_id is not None:
                prefix = self._run_id + ":"
                if type(parent_id) is not str or not parent_id.startswith(prefix):
                    raise ValueError("parent must be an event in this run")
                suffix = parent_id[len(prefix):]
                if not re.fullmatch(r"[1-9][0-9]{0,15}", suffix):
                    raise ValueError("invalid parent event ID")
                if int(suffix) > self._seq:
                    raise ValueError("parent event has not occurred")
            payload = _validated_payload(data)
            time = _timestamp(self._clock())
            next_seq = _bounded_int(self._seq + 1, 1, MAX_SAFE_INTEGER, "sequence")
            event = {
                "schema": SCHEMA, "runId": self._run_id, "seq": next_seq,
                "id": f"{self._run_id}:{next_seq}", "time": time, "kind": kind,
                "parentId": parent_id, "conversationId": conversation_id, "data": payload,
            }
            line = (json.dumps(event, ensure_ascii=True, allow_nan=False,
                               separators=(",", ":")) + "\n").encode("ascii")
            if len(line) > MAX_RECORD_BYTES:
                raise ValueError("trace record exceeds byte limit")
            # Validation is complete before advancing state or touching disk.
            self._seq = next_seq
            if len(self._records) == self._capacity:
                self._dropped_ring += 1
            self._records.append(event)
            self._append_journal(line)
            return deepcopy(event)

    def snapshot(self):
        with self._lock:
            return deepcopy(list(self._records))

    def since(self, cursor=0):
        with self._lock:
            _bounded_int(cursor, 0, self._seq, "cursor")
            return {
                "cursor": self._seq,
                "gap": bool(self._records and cursor < self._records[0]["seq"] - 1),
                "records": deepcopy([event for event in self._records if event["seq"] > cursor]),
            }

    def status(self):
        with self._lock:
            return {
                "runId": self._run_id, "cursor": self._seq,
                "retained": len(self._records), "capacity": self._capacity,
                "droppedRing": self._dropped_ring, "droppedDisk": self._dropped_disk,
                "closed": self._closed,
                "journal": {
                    "enabled": self._journal_enabled,
                    "writable": self._fd is not None and not self._closed,
                    "bytesWritten": self._journal_bytes, "maxBytes": self._journal_limit,
                    "recordsWritten": self._journal_records, "error": self._journal_error,
                },
            }

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._fd is not None:
                try:
                    os.close(self._fd)
                except OSError as error:
                    if self._journal_error is None:
                        self._journal_error = _error_code(error, "JOURNAL_CLOSE_FAILED")
                finally:
                    self._fd = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def create_trace_store(**kwargs):
    return TraceStore(**kwargs)
