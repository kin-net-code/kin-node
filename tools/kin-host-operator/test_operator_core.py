import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

from operator_core import HostOperator


class OperatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.token = object()
        self.db = self.root / "receipts.sqlite"
        self.op = HostOperator(self.db, self.root, self.token, max_timeout_seconds=2)

    def tearDown(self):
        self.op.close()
        self.tmp.cleanup()

    def submit(self, command, **kwargs):
        return self.op.submit(self.token, str(uuid.uuid4()), command,
                              timeout_seconds=kwargs.pop("timeout_seconds", 1), **kwargs)

    def finished(self, job):
        until = time.monotonic() + 4
        while time.monotonic() < until:
            receipt = self.op.read(self.token, job["job_id"])
            if receipt["state"] != "running":
                return receipt
            time.sleep(0.01)
        self.fail("job did not finish")

    def test_command_execution_and_exit_status(self):
        result = self.finished(self.submit("printf 'HOST-OP-TEST'; printf 'err' >&2; exit 7"))
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["exit_code"], 7)
        self.assertEqual(result["output"], "HOST-OP-TESTerr")
        self.assertEqual(os.stat(self.db).st_mode & 0o777, 0o600)

    def test_same_request_has_one_side_effect_and_survives_restart(self):
        rid = str(uuid.uuid4())
        command = "printf x >> counter; printf done"
        first = self.op.submit(self.token, rid, command, timeout_seconds=1)
        again = self.op.submit(self.token, rid, command, timeout_seconds=1)
        self.assertEqual(first["job_id"], again["job_id"])
        self.finished(first)
        self.op.close()
        self.op = HostOperator(self.db, self.root, self.token, max_timeout_seconds=2)
        again = self.op.submit(self.token, rid, command, timeout_seconds=1)
        self.assertEqual(first["job_id"], again["job_id"])
        self.assertEqual((self.root / "counter").read_text(), "x")
        self.assertNotIn(command.encode(), self.db.read_bytes())

    def test_changed_payload_rejected(self):
        rid = str(uuid.uuid4())
        job = self.op.submit(self.token, rid, "printf first", timeout_seconds=1)
        with self.assertRaises(ValueError):
            self.op.submit(self.token, rid, "printf second", timeout_seconds=1)
        self.finished(job)

    def test_silent_timeout_is_bounded(self):
        started = time.monotonic()
        result = self.finished(self.submit("sleep 10", timeout_seconds=0.1))
        self.assertEqual(result["state"], "timed_out")
        self.assertLess(time.monotonic() - started, 1.5)

    def test_cancel_and_single_concurrency(self):
        job = self.submit("sleep 10", timeout_seconds=2)
        with self.assertRaises(RuntimeError):
            self.submit("printf second")
        self.op.cancel(self.token, job["job_id"])
        self.assertEqual(self.finished(job)["state"], "cancelled")

    def test_output_is_bounded_while_child_finishes(self):
        result = self.finished(self.submit("head -c 20000 /dev/zero", output_limit_bytes=64))
        self.assertEqual(result["state"], "succeeded")
        self.assertEqual(len(result["output"].encode()), 64)
        self.assertTrue(result["truncated"])

    def test_all_api_calls_require_adapter_principal(self):
        job = self.finished(self.submit("printf permitted"))
        for fn, args in ((self.op.status, ()), (self.op.read, (job["job_id"],)),
                         (self.op.cancel, (job["job_id"],)),
                         (self.op.submit, (str(uuid.uuid4()), "printf forbidden"))):
            with self.assertRaises(PermissionError):
                fn(object(), *args)

    def test_unknown_restart_blocks_new_execution_without_replay(self):
        job = self.finished(self.submit("printf once >> marker"))
        self.op.close()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE jobs SET state='running' WHERE job_id=?", (job["job_id"],))
        self.op = HostOperator(self.db, self.root, self.token, max_timeout_seconds=2)
        self.assertEqual(self.op.read(self.token, job["job_id"])["state"], "unknown")
        self.assertTrue(self.op.status(self.token)["blocked_unknown"])
        with self.assertRaises(RuntimeError):
            self.submit("printf twice >> marker")
        self.assertEqual((self.root / "marker").read_text(), "once")

    def test_second_runner_cannot_reclassify_running_job(self):
        job = self.submit("sleep 1", timeout_seconds=2)
        with self.assertRaises(BlockingIOError):
            HostOperator(self.db, self.root, self.token, max_timeout_seconds=2)
        self.assertEqual(self.op.read(self.token, job["job_id"])["state"], "running")
        self.op.cancel(self.token, job["job_id"])
        self.finished(job)

    def test_deliberate_environment_does_not_inherit_ambient_secret(self):
        os.environ["KIN_TEST_AMBIENT_SECRET"] = "must-not-inherit"
        try:
            result = self.finished(self.submit("printf '%s' \"${KIN_TEST_AMBIENT_SECRET-unset}\""))
            self.assertEqual(result["output"], "unset")
        finally:
            del os.environ["KIN_TEST_AMBIENT_SECRET"]

    def test_cwd_validation_and_ledger_full(self):
        with self.assertRaises(ValueError):
            self.submit("pwd", cwd="..")
        self.op.max_jobs = 1
        job = self.finished(self.submit("pwd"))
        self.assertEqual(job["output"].strip(), str(self.root))
        with self.assertRaises(RuntimeError):
            self.submit("printf ledger-full")

    def test_close_cancels_silent_command(self):
        job = self.submit("sleep 10", timeout_seconds=2)
        self.op.close()
        self.op = HostOperator(self.db, self.root, self.token, max_timeout_seconds=2)
        self.assertEqual(self.op.read(self.token, job["job_id"])["state"], "cancelled")

    def test_leader_is_unreaped_until_group_cleanup(self):
        real_killpg = os.killpg
        observed = []
        def checked_killpg(pid, sig):
            observed.append(os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT))
            return real_killpg(pid, sig)
        with patch("operator_core.os.killpg", checked_killpg):
            result = self.finished(self.submit("printf exited"))
        self.assertEqual(result["state"], "succeeded")
        self.assertTrue(observed)
        self.assertTrue(all(item is not None for item in observed))

    def test_final_storage_failure_blocks_further_side_effects(self):
        original = self.op._db
        class FailFinalWrite:
            def execute(self, sql, params=()):
                if "UPDATE jobs SET state=" in sql:
                    raise sqlite3.OperationalError("private-details-not-reported")
                return original.execute(sql, params)
            def commit(self):
                return original.commit()
            def close(self):
                return original.close()
        self.op._db = FailFinalWrite()
        result = self.finished(self.submit("printf happened >> effects"))
        self.assertEqual(result["state"], "unknown")
        self.assertTrue(self.op.status(self.token)["blocked_unknown"])
        with self.assertRaises(RuntimeError):
            self.submit("printf again >> effects")
        self.assertEqual((self.root / "effects").read_text(), "happened")
        self.assertNotIn("private-details", result["reason"])

    def test_nonprivate_or_symlink_state_directory_rejected(self):
        public = self.root / "public"
        public.mkdir(mode=0o755)
        with self.assertRaises(ValueError):
            HostOperator(public / "state.sqlite", self.root, self.token)
        link = self.root / "link"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            HostOperator(link / "another.sqlite", self.root, self.token)


if __name__ == "__main__":
    unittest.main()
