"""Independent failure and integrity checks for the introspection receipt store."""

from concurrent.futures import ThreadPoolExecutor
import errno
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from trace_store import TraceStore, create_trace_store


RUN = "11111111-1111-4111-8111-111111111111"
CONVERSATION = "22222222-2222-4222-8222-222222222222"
NOW = "2026-12-15T09:00:00.000Z"


def make_store(**kwargs):
    return TraceStore(run_id=RUN, clock=lambda: NOW, **kwargs)


class TraceStoreTests(unittest.TestCase):
    def test_receipts_are_causal_and_state_reset_is_explicit(self):
        store = make_store()
        first = store.record("activation.evaluated", {"scores": [0.9, 0.1]},
                             conversation_id=CONVERSATION)
        second = store.record("state.reset", {"previous": ["engineering"], "active": []},
                              parent_id=first["id"], conversation_id=CONVERSATION)
        self.assertEqual(first["schema"], "kin.introspection/0.1")
        self.assertEqual(first["time"], NOW)
        self.assertEqual(first["id"], RUN + ":1")
        self.assertEqual(second["parentId"], first["id"])
        self.assertEqual(second["conversationId"], CONVERSATION)
        self.assertEqual(second["seq"], 2)

    def test_input_and_all_read_views_are_detached(self):
        store = make_store()
        payload = {"scores": [0.5], "metadata": {"source": "measured"}}
        event = store.record("activation.evaluated", payload)
        payload["scores"][0] = 9
        event["data"]["scores"][0] = 8
        snapshot = store.snapshot()
        snapshot[0]["data"]["metadata"]["source"] = "changed"
        records = store.since()["records"]
        records.clear()
        status = store.status()
        status["journal"]["error"] = "invented"
        self.assertEqual(store.snapshot()[0]["data"]["scores"], [0.5])
        self.assertEqual(store.snapshot()[0]["data"]["metadata"]["source"], "measured")
        self.assertIsNone(store.status()["journal"]["error"])

    def test_ring_eviction_and_cursor_gaps_are_reported(self):
        store = make_store(capacity=2)
        first = store.record("activation.evaluated", {"score": 0.1})
        store.record("activation.evaluated", {"score": 0.2})
        store.record("outcome.reported", {"rating": "useful"}, parent_id=first["id"])
        self.assertEqual([e["seq"] for e in store.snapshot()], [2, 3])
        self.assertTrue(store.since(0)["gap"])
        self.assertFalse(store.since(1)["gap"])
        self.assertEqual([e["seq"] for e in store.since(2)["records"]], [3])
        self.assertEqual(store.since(3)["records"], [])
        self.assertEqual(store.status()["droppedRing"], 1)
        for cursor in (-1, 4, True, 0.5, "0"):
            with self.subTest(cursor=cursor), self.assertRaises(ValueError):
                store.since(cursor)

    def test_invalid_parent_conversation_or_kind_consumes_no_sequence(self):
        store = make_store()
        for kwargs in ({"parent_id": RUN + ":1"},
                       {"parent_id": RUN + ":01"},
                       {"parent_id": CONVERSATION + ":1"},
                       {"conversation_id": "person-name"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                store.record("activation.evaluated", {"score": 0.5}, **kwargs)
        with self.assertRaises(ValueError):
            store.record("unknown", {"score": 0.5})
        self.assertEqual(store.status()["cursor"], 0)
        self.assertEqual(store.record("activation.evaluated", {})["seq"], 1)

    def test_raw_text_and_credentials_are_rejected_recursively(self):
        store = make_store()
        for key in ("text", "rawText", "raw_text", "PROMPT", "transcript", "messages",
                    "credentials", "token", "api-key", "authorization"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                store.record("activation.evaluated", {"nested": [{key: "private"}]})
        self.assertEqual(store.snapshot(), [])

    def test_non_json_nonfinite_and_excessive_payloads_are_rejected(self):
        store = make_store()
        cycle = {}
        cycle["nested"] = cycle
        deep = {}
        cursor = deep
        for _ in range(10):
            cursor["nested"] = {}
            cursor = cursor["nested"]
        invalid = [{"value": float("nan")}, {"value": float("inf")},
                   {"value": 2**80}, {"value": (1, 2)}, {"value": object()},
                   {1: "invalid key"}, {"value": "x" * 4097},
                   {"value": [0] * 4097}, {"value": ["x" * 4096] * 9}, cycle, deep]
        for payload in invalid:
            with self.subTest(payload_type=type(payload).__name__), self.assertRaises(ValueError):
                store.record("activation.evaluated", payload)
        self.assertEqual(store.status()["cursor"], 0)

    def test_invalid_configuration_and_clock_fail_before_receipts(self):
        for kwargs in ({"capacity": 0}, {"capacity": True}, {"capacity": 10001},
                       {"max_journal_bytes": 0}, {"max_journal_bytes": 17 * 1024 * 1024},
                       {"run_id": "invalid"}, {"clock": 3}, {"journal_path": ""}):
            with self.subTest(kwargs=kwargs), self.assertRaises((ValueError, TypeError)):
                TraceStore(**kwargs)
        for clock in (lambda: "not-a-date", lambda: "2026-12-15T09:00:00", lambda: 1):
            store = TraceStore(clock=clock)
            with self.assertRaises(ValueError):
                store.record("activation.evaluated", {})
            self.assertEqual(store.status()["cursor"], 0)

    def test_default_is_memory_only_and_factory_is_usable(self):
        store = create_trace_store()
        store.record("activation.evaluated", {})
        self.assertFalse(store.status()["journal"]["enabled"])
        self.assertFalse(store.status()["journal"]["writable"])
        self.assertEqual(store.status()["droppedDisk"], 0)

    def test_private_journal_survives_close_as_readable_jsonl(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            with make_store(journal_path=path) as store:
                first = store.record("activation.evaluated", {"scores": [0.2, 0.8]})
                second = store.record("execution.reported", {"status": "completed"},
                                      parent_id=first["id"])
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(store.status()["journal"]["recordsWritten"], 2)
            self.assertEqual([json.loads(line) for line in path.read_text().splitlines()],
                             [first, second])
            self.assertEqual(store.status()["journal"]["bytesWritten"], path.stat().st_size)
            self.assertFalse(store.status()["journal"]["writable"])
            self.assertEqual(store.snapshot(), [first, second])
            store.close()
            with self.assertRaises(RuntimeError):
                store.record("activation.evaluated", {})

    def test_existing_journal_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "existing.jsonl"
            original = b"previous evidence\n"
            path.write_bytes(original)
            with make_store(journal_path=path) as store:
                receipt = store.record("activation.evaluated", {"score": 0.4})
                self.assertEqual(receipt["seq"], 1)
                self.assertEqual(store.status()["journal"]["error"], "EEXIST")
                self.assertEqual(store.status()["droppedDisk"], 1)
            self.assertEqual(path.read_bytes(), original)

    def test_symlink_journal_target_is_not_followed(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "protected"
            target.write_text("unchanged")
            link = Path(directory) / "trace.jsonl"
            link.symlink_to(target)
            with make_store(journal_path=link) as store:
                store.record("activation.evaluated", {})
                self.assertFalse(store.status()["journal"]["writable"])
                self.assertEqual(store.status()["droppedDisk"], 1)
            self.assertEqual(target.read_text(), "unchanged")

    def test_journal_cap_is_explicit_and_memory_continues(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            with make_store(journal_path=path, max_journal_bytes=1) as store:
                store.record("activation.evaluated", {"score": 0.4})
                store.record("activation.evaluated", {"score": 0.5})
                status = store.status()
                self.assertEqual(status["retained"], 2)
                self.assertEqual(status["droppedDisk"], 2)
                self.assertEqual(status["journal"]["error"], "JOURNAL_LIMIT")
                self.assertEqual(status["journal"]["bytesWritten"], 0)
                self.assertEqual(path.stat().st_size, 0)

    def test_io_failure_is_observable_and_not_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            with make_store(journal_path=path) as store:
                with patch("trace_store.os.fsync", side_effect=OSError(errno.EIO, "private path")) as fsync:
                    store.record("activation.evaluated", {"score": 0.4})
                    store.record("activation.evaluated", {"score": 0.5})
                    self.assertEqual(fsync.call_count, 1)
                status = store.status()
                self.assertEqual(status["retained"], 2)
                self.assertEqual(status["journal"]["error"], "EIO")
                self.assertEqual(status["droppedDisk"], 2)
                self.assertEqual(status["journal"]["recordsWritten"], 0)
                self.assertNotIn("private path", json.dumps(status))

    def test_invalid_payload_never_advances_disk_or_memory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            with make_store(journal_path=path) as store:
                with self.assertRaises(ValueError):
                    store.record("activation.evaluated", {"text": "private"})
                self.assertEqual(store.status()["cursor"], 0)
                self.assertEqual(store.status()["journal"]["bytesWritten"], 0)
                self.assertEqual(path.read_bytes(), b"")

    def test_threads_receive_unique_ordered_sequences(self):
        store = make_store()
        with ThreadPoolExecutor(max_workers=4) as pool:
            receipts = list(pool.map(
                lambda i: store.record("activation.evaluated", {"index": i}), range(64)))
        self.assertEqual(sorted(event["seq"] for event in receipts), list(range(1, 65)))
        self.assertEqual([event["seq"] for event in store.snapshot()], list(range(1, 65)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
