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

from supervisor import Policy, run_worker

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

    def run_case(self, mode, policy=None, cancel=None, extra=()):
        run_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
        result = run_worker([sys.executable, str(FIXTURE), mode, *extra],
                            policy=policy or self.policy, state_root=self.root,
                            run_id=run_id, attempt_id=attempt_id, cancel=cancel)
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


if __name__ == "__main__":
    unittest.main()
