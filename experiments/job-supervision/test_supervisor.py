import dataclasses
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest import mock

from supervisor import AuditContext, Policy, run_worker

FIXTURE = Path(__file__).parent / "fixtures" / "worker.py"


class WatchdogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.root.chmod(0o700)
        self.policy = Policy(wall_seconds=0.6, heartbeat_seconds=0.18,
                             progress_seconds=0.3, terminate_grace_seconds=0.03)

    def tearDown(self):
        self.tmp.cleanup()

    def run_case(self, mode, policy=None, cancel=None, extra=(), audit_context=None):
        run_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
        result = run_worker([sys.executable, str(FIXTURE), mode, *extra],
                            policy=policy or self.policy, state_root=self.root,
                            run_id=run_id, attempt_id=attempt_id, cancel=cancel,
                            audit_context=audit_context)
        folder = self.root / attempt_id
        self.assertEqual(result, json.loads((folder / "receipt.json").read_text()))
        self.assertLess((folder / "lifecycle.jsonl").stat().st_size, 8192)
        self.assertEqual((folder / "receipt.json").stat().st_mode & 0o777, 0o600)
        return result, folder

    def test_ordinary_exit_and_failure(self):
        good, _ = self.run_case("exit")
        self.assertEqual((good["state"], good["exit_code"]), ("succeeded", 0))
        bad, _ = self.run_case("fail")
        self.assertEqual((bad["state"], bad["exit_code"]), ("failed", 7))

    def test_silent_worker_stalls(self):
        result, _ = self.run_case("silent")
        self.assertEqual((result["state"], result["reason"]), ("stalled", "heartbeat_stall"))

    def test_heartbeat_is_not_progress(self):
        result, _ = self.run_case("heartbeat")
        self.assertEqual(result["reason"], "progress_stall")
        self.assertGreater(result["heartbeats"], 0)
        self.assertEqual(result["claimed_progress_events"], 0)

    def test_progress_cannot_extend_wall_deadline(self):
        p = dataclasses.replace(self.policy, wall_seconds=0.35)
        started = time.monotonic()
        result, _ = self.run_case("progress", p)
        self.assertEqual((result["state"], result["reason"]), ("timed_out", "wall_timeout"))
        self.assertGreater(result["claimed_progress_events"], 0)
        self.assertFalse(result["progress_verified"])
        self.assertLess(time.monotonic() - started, 1.2)

    def test_output_is_bounded_separate_untrusted_artifact(self):
        p = dataclasses.replace(self.policy, output_bytes=1024, retain_output=True)
        result, folder = self.run_case("flood", p)
        self.assertEqual(result["reason"], "output_limit")
        self.assertTrue(result["output_truncated"])
        self.assertEqual((folder / "output.untrusted.bin").stat().st_size, 1024)
        self.assertEqual(result["output_retained_bytes"], 1024)

    def test_cancellation(self):
        cancel = threading.Event()
        timer = threading.Timer(0.1, cancel.set)
        timer.start()
        try:
            result, _ = self.run_case("progress", cancel=cancel)
        finally:
            timer.join()
        self.assertEqual((result["state"], result["reason"]), ("cancelled", "cancelled"))

    def test_cleanup_owns_only_spawned_group(self):
        canary = subprocess.Popen([sys.executable, str(FIXTURE), "silent"],
                                  start_new_session=True)
        try:
            p = dataclasses.replace(self.policy, retain_output=True)
            result, folder = self.run_case("descendant", p)
            self.assertIsNone(canary.poll())
            self.assertEqual(result["cleanup"], "direct_child_reaped_group_signalled")
            pid = int((folder / "output.untrusted.bin").read_text().strip())
            if Path("/proc").exists():
                status = Path("/proc") / str(pid) / "stat"
                self.assertTrue(not status.exists() or status.read_text().split()[2] == "Z")
        finally:
            canary.terminate()
            canary.wait(timeout=1)

    def test_policy_and_state_validation_before_spawn(self):
        for field, value in [("wall_seconds", float("nan")), ("heartbeat_seconds", 0),
                             ("progress_seconds", True), ("output_bytes", True),
                             ("terminate_grace_seconds", -1)]:
            with self.subTest(field=field), mock.patch("supervisor.subprocess.Popen") as spawn:
                with self.assertRaises(ValueError):
                    self.run_case("exit", dataclasses.replace(self.policy, **{field: value}))
                spawn.assert_not_called()
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            self.run_case("exit")

    def test_receipts_exclude_args_environment_and_raw_output(self):
        with mock.patch.dict(os.environ, {"SECRET_SENTINEL": "ENV_SECRET_SENTINEL"}):
            result, folder = self.run_case("exit", extra=("ARG_SECRET_SENTINEL",))
        for path in [folder / "lifecycle.jsonl", folder / "receipt.json"]:
            data = path.read_text()
            self.assertNotIn("ARG_SECRET_SENTINEL", data)
            self.assertNotIn("ENV_SECRET_SENTINEL", data)
            self.assertNotIn("fixture complete", data)
        self.assertFalse((folder / "output.untrusted.bin").exists())
        self.assertEqual(result["output_retained_bytes"], 0)

    def test_attempt_id_is_not_replayed(self):
        result, _ = self.run_case("exit")
        with mock.patch("supervisor.subprocess.Popen") as spawn:
            with self.assertRaises(FileExistsError):
                run_worker([sys.executable, str(FIXTURE), "exit"], policy=self.policy,
                           state_root=self.root, run_id=result["run_id"],
                           attempt_id=result["attempt_id"])
            spawn.assert_not_called()

    def test_deadline_runs_while_receipt_storage_blocks(self):
        real_spawn, real_fsync = subprocess.Popen, os.fsync
        children, observed = [], []
        count = 0
        def spawn(*args, **kwargs):
            child = real_spawn(*args, **kwargs)
            children.append(child)
            return child
        def fsync(fd):
            nonlocal count
            count += 1
            real_fsync(fd)
            if count == 5:  # Running-receipt fsync, after watchdog startup.
                time.sleep(0.4)
                observation = os.waitid(os.P_PID, children[0].pid,
                                        os.WEXITED | os.WNOHANG | os.WNOWAIT)
                observed.append(observation)
        p = dataclasses.replace(self.policy, wall_seconds=0.3,
                                heartbeat_seconds=0.2, progress_seconds=0.2)
        with mock.patch("supervisor.subprocess.Popen", side_effect=spawn), \
             mock.patch("supervisor.os.fsync", side_effect=fsync):
            result, _ = self.run_case("progress", p)
        self.assertIsNotNone(observed[0])
        self.assertEqual(observed[0].si_status, signal.SIGKILL)
        self.assertEqual((result["state"], result["reason"]), ("timed_out", "wall_timeout"))

    def test_audit_failure_does_not_skip_owned_child_cleanup(self):
        real_fsync = os.fsync
        count = 0
        def fsync(fd):
            nonlocal count
            count += 1
            if count == 7:  # Spawned audit event.
                raise OSError("synthetic audit storage failure")
            real_fsync(fd)
        with mock.patch("supervisor.os.fsync", side_effect=fsync):
            result, _ = self.run_case("progress")
        self.assertEqual(result["state"], "unknown")
        self.assertFalse(result["audit_complete"])
        self.assertEqual(result["cleanup"], "direct_child_reaped_group_signalled")

    def test_audit_context_is_retained_before_spawn_and_in_terminal_events(self):
        context = AuditContext("request:fixture-7", "1" * 64,
                               "sha256:" + "3" * 64, "2" * 64)
        expected = {"status": "references_bound", "verification": "not_performed",
                    "links": {"request_id": "request:fixture-7",
                              "request_digest": "1" * 64,
                              "authority_ref": "sha256:" + "3" * 64,
                              "context_digest": "2" * 64}}
        real_spawn = subprocess.Popen
        def spawn(*args, **kwargs):
            initial_path = next(self.root.glob("*/receipt.json"))
            initial = json.loads(initial_path.read_text())
            self.assertEqual(initial["state"], "admitting")
            self.assertEqual(initial["audit_context"], expected)
            return real_spawn(*args, **kwargs)
        with mock.patch("supervisor.subprocess.Popen", side_effect=spawn):
            result, folder = self.run_case("exit", audit_context=context)
        self.assertEqual(result["audit_context"], expected)
        self.assertNotEqual(result["run_id"], context.request_id)
        self.assertNotEqual(result["attempt_id"], context.request_id)
        events = [json.loads(line) for line in (folder / "lifecycle.jsonl").read_text().splitlines()]
        self.assertEqual(events[0]["event"], "admitted")
        self.assertEqual(events[-1]["event"], "finished")
        self.assertTrue(all(event["audit_context"] == expected for event in events))

    def test_audit_context_accepts_canonical_authority_uuid_reference(self):
        authority = "urn:uuid:" + str(uuid.uuid4())
        context = AuditContext("r" * 128, "a" * 64, authority, "b" * 64)
        result, _ = self.run_case("exit", audit_context=context)
        self.assertEqual(result["audit_context"]["links"]["authority_ref"], authority)
        self.assertEqual(len(result["audit_context"]["links"]["request_id"]), 128)

    def test_invalid_audit_context_prevents_state_and_worker_effects(self):
        good = AuditContext("request:fixture", "a" * 64,
                            "sha256:" + "b" * 64, "c" * 64)
        invalid = [object(), {}, dataclasses.replace(good, request_id="x" * 129),
                   dataclasses.replace(good, request_id="raw prompt with spaces"),
                   dataclasses.replace(good, request_id="request\nforged-event"),
                   dataclasses.replace(good, authority_ref="https://host/?token=value"),
                   dataclasses.replace(good, authority_ref="sha256:" + "b" * 65),
                   dataclasses.replace(good, authority_ref="urn:uuid:NOT-A-UUID"),
                   dataclasses.replace(good, authority_ref="urn:uuid:" + "a" * 4096),
                   dataclasses.replace(good, request_digest="a" * 63),
                   dataclasses.replace(good, context_digest="A" * 64),
                   dataclasses.replace(good, context_digest=object()),
                   dataclasses.replace(good, request_id=["unserializable-reference"])]
        for context in invalid:
            with self.subTest(context_type=type(context).__name__), \
                 mock.patch("supervisor.subprocess.Popen") as spawn:
                with self.assertRaises(ValueError):
                    self.run_case("exit", audit_context=context)
                spawn.assert_not_called()
                self.assertEqual(list(self.root.iterdir()), [])

    def test_omitted_audit_context_is_explicitly_unbound(self):
        result, folder = self.run_case("exit")
        expected = {"status": "unbound", "links": None, "verification": "not_performed"}
        self.assertEqual(result["audit_context"], expected)
        events = [json.loads(line) for line in (folder / "lifecycle.jsonl").read_text().splitlines()]
        self.assertTrue(all(event["audit_context"] == expected for event in events))


if __name__ == "__main__":
    unittest.main()
