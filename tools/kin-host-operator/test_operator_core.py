import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch

from operator_core import (BusyError, CapacityFullError, HostOperator,
                           LedgerError, PreemptionError, UnknownStateError)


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
                         (self.op.clear, ()),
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
        self.assertTrue(self.op.status(self.token)["capacity_full"])
        self.assertFalse(self.op.status(self.token)["retention_unlimited"])
        with self.assertRaises(CapacityFullError):
            self.submit("printf ledger-full")

    def test_more_than_128_completed_commands_keep_receipts_and_dedupe_after_restart(self):
        requests = []
        for number in range(130):
            request_id = str(uuid.uuid4())
            command = "printf x >> counter; printf 'receipt-%s'" % number
            receipt = self.finished(self.op.submit(
                self.token, request_id, command, timeout_seconds=1))
            self.assertEqual(receipt["state"], "succeeded")
            self.assertEqual(receipt["output"], "receipt-%s" % number)
            requests.append((request_id, command, receipt))

        status = self.op.status(self.token)
        self.assertEqual(status["retained_jobs"], 130)
        self.assertEqual(status["max_jobs"], 0)
        self.assertTrue(status["retention_unlimited"])
        self.assertFalse(status["capacity_full"])
        self.assertFalse(status["busy"])

        self.op.close()
        self.op = HostOperator(self.db, self.root, self.token, max_timeout_seconds=2)
        for request_id, command, receipt in (requests[0], requests[-1]):
            self.assertEqual(self.op.read(self.token, receipt["job_id"]), receipt)
            self.assertEqual(self.op.submit(
                self.token, request_id, command, timeout_seconds=1), receipt)
        self.assertEqual((self.root / "counter").read_text(), "x" * 130)
        self.finished(self.submit("printf y >> counter"))
        self.assertEqual((self.root / "counter").read_text(), "x" * 130 + "y")
        self.assertEqual(self.op.status(self.token)["retained_jobs"], 131)

    def test_full_finite_ledger_recovers_by_configuration_without_deleting_rows(self):
        self.op.max_jobs = 1
        request_id = str(uuid.uuid4())
        command = "printf once >> marker"
        receipt = self.finished(self.op.submit(
            self.token, request_id, command, timeout_seconds=1))
        with self.assertRaises(CapacityFullError):
            self.submit("printf forbidden >> marker")
        self.assertEqual(self.op.submit(
            self.token, request_id, command, timeout_seconds=1), receipt)
        self.assertEqual((self.root / "marker").read_text(), "once")

        self.op.close()
        self.op = HostOperator(self.db, self.root, self.token,
                               max_timeout_seconds=2, max_jobs=0)
        self.assertEqual(self.op.read(self.token, receipt["job_id"]), receipt)
        self.assertFalse(self.op.status(self.token)["capacity_full"])
        self.finished(self.submit("printf later >> marker"))
        self.assertEqual((self.root / "marker").read_text(), "oncelater")
        self.assertEqual(self.op.status(self.token)["retained_jobs"], 2)

    def test_retained_ceiling_rejects_noninteger_and_negative_values(self):
        for invalid in (-1, 0.5, "0", None, True):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                HostOperator(self.root / "invalid.sqlite", self.root,
                             self.token, max_jobs=invalid)

    def test_force_bypasses_finite_capacity_and_archive_keeps_retry_identity(self):
        self.op.max_jobs = 1
        request_id = str(uuid.uuid4())
        command = "printf x >> counter; printf original"
        first = self.finished(self.op.submit(self.token, request_id, command,
                                             timeout_seconds=1))
        with self.assertRaises(CapacityFullError):
            self.submit("printf forbidden >> counter")
        forced = self.finished(self.submit("printf y >> counter", force=True))
        self.assertTrue(forced["force_requested"])
        self.assertEqual(self.op.status(self.token)["retained_jobs"], 2)
        cleared = self.op.clear(self.token)
        self.assertEqual(cleared["cleared_jobs"], 2)
        self.assertEqual(cleared["retained_jobs"], 0)
        self.assertEqual(cleared["archived_jobs"], 2)
        self.assertEqual(self.op.clear(self.token)["cleared_jobs"], 0)
        archived = self.op.read(self.token, first["job_id"])
        self.assertTrue(archived["archived"])
        self.assertEqual(archived["output"], "original")
        self.assertEqual(self.op.cancel(self.token, first["job_id"]), archived)
        self.op.close()
        self.op = HostOperator(self.db, self.root, self.token,
                               max_timeout_seconds=2, max_jobs=1)
        for force in (False, True):
            self.assertEqual(self.op.submit(self.token, request_id, command,
                                            timeout_seconds=1, force=force), archived)
        self.assertEqual((self.root / "counter").read_text(), "xy")
        self.assertEqual(self.finished(self.submit("printf fresh"))["state"], "succeeded")

    def test_force_waits_for_real_process_cleanup_before_replacement(self):
        old = self.submit("printf '%s' $$ > old-pid; "
                          "while :; do printf x >> heartbeat; sleep 0.01; done",
                          timeout_seconds=2)
        until = time.monotonic() + 1
        while not (self.root / "heartbeat").exists():
            self.assertLess(time.monotonic(), until)
            time.sleep(0.005)
        request_id = str(uuid.uuid4())
        new = self.finished(self.op.submit(self.token, request_id,
            "if kill -0 \"$(cat old-pid)\" 2>/dev/null; then exit 41; fi; "
            "before=$(wc -c < heartbeat); sleep 0.06; "
            "test \"$before\" = \"$(wc -c < heartbeat)\" && printf replacement",
            timeout_seconds=1, force=True))
        previous = self.op.read(self.token, old["job_id"])
        self.assertEqual(new["state"], "succeeded")
        self.assertEqual(new["output"], "replacement")
        self.assertEqual(previous["state"], "cancelled")
        self.assertTrue(previous["cancel_requested"])
        self.assertEqual(previous["preempted_by_request_id"], request_id)
        self.assertEqual(new["preempted_job_id"], old["job_id"])
        self.assertGreaterEqual(new["created_at"], previous["finished_at"])

    def test_force_validation_and_duplicate_lookup_never_cancel_unrelated_work(self):
        request_id = str(uuid.uuid4())
        original = self.finished(self.op.submit(self.token, request_id, "printf once",
                                                 timeout_seconds=1, force=True))
        active = self.submit("sleep 10", timeout_seconds=2)
        self.assertEqual(self.op.submit(self.token, request_id, "printf once",
                                        timeout_seconds=1, force=True), original)
        with self.assertRaises(ValueError):
            self.op.submit(self.token, request_id, "printf conflict",
                           timeout_seconds=1, force=True)
        for invalid in (1, "true", None):
            with self.subTest(force=invalid), self.assertRaises(ValueError):
                self.submit("printf invalid", force=invalid)
        for invalid in ({"cwd": ".."}, {"cwd": "missing"},
                        {"timeout_seconds": 99}, {"output_limit_bytes": True}):
            with self.subTest(arguments=invalid), self.assertRaises(ValueError):
                self.submit("printf invalid", force=True, **invalid)
        with self.assertRaises(PermissionError):
            self.op.submit(object(), str(uuid.uuid4()), "printf invalid",
                           timeout_seconds=1, force=True)
        current = self.op.read(self.token, active["job_id"])
        self.assertEqual(current["state"], "running")
        self.assertFalse(current["cancel_requested"])
        self.assertEqual(self.op.status(self.token)["active_job_id"], active["job_id"])
        # Clearing completed history is independent of admission and does not
        # cancel the active process or forget a previous forced request.
        self.assertEqual(self.op.clear(self.token)["cleared_jobs"], 1)
        self.assertTrue(self.op.submit(self.token, request_id, "printf once",
                                       timeout_seconds=1, force=True)["archived"])
        self.assertFalse(self.op.read(self.token, active["job_id"])["cancel_requested"])
        self.op.cancel(self.token, active["job_id"])
        self.finished(active)

    def test_force_acknowledges_unknown_without_relabeling_or_replaying_it(self):
        request_id = str(uuid.uuid4())
        command = "printf once >> marker; printf old-output"
        first = self.finished(self.op.submit(self.token, request_id, command,
                                             timeout_seconds=1))
        self.op.close()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE jobs SET state='running' WHERE job_id=?", (first["job_id"],))
        self.op = HostOperator(self.db, self.root, self.token, max_timeout_seconds=2)
        unknown = self.op.read(self.token, first["job_id"])
        self.assertEqual(self.op.clear(self.token)["cleared_jobs"], 0)
        with self.assertRaises(UnknownStateError):
            self.submit("printf forbidden >> marker")
        # A replay is not a new administrative action, even with force=true.
        self.assertEqual(self.op.submit(self.token, request_id, command,
                                        timeout_seconds=1, force=True), unknown)
        self.assertTrue(self.op.status(self.token)["blocked_unknown"])
        forced = self.finished(self.submit("printf next >> marker", force=True))
        acknowledged = self.op.read(self.token, first["job_id"])
        self.assertEqual(acknowledged["state"], "unknown")
        self.assertEqual(acknowledged["reason"], "restart_uncertain")
        self.assertEqual(acknowledged["output"], "old-output")
        self.assertEqual(acknowledged["finished_at"], unknown["finished_at"])
        self.assertIsNotNone(acknowledged["unknown_acknowledged_at"])
        self.assertEqual(acknowledged["unknown_acknowledged_by_request_id"], forced["request_id"])
        self.assertEqual(forced["acknowledged_unknown_jobs"], 1)
        self.assertFalse(self.op.status(self.token)["blocked_unknown"])
        self.assertEqual(self.op.clear(self.token)["cleared_jobs"], 2)
        self.op.close()
        self.op = HostOperator(self.db, self.root, self.token, max_timeout_seconds=2)
        replay = self.op.submit(self.token, request_id, command, timeout_seconds=1)
        self.assertEqual(replay["state"], "unknown")
        self.assertTrue(replay["archived"])
        self.assertEqual(replay["unknown_acknowledged_at"], acknowledged["unknown_acknowledged_at"])
        self.assertEqual((self.root / "marker").read_text(), "oncenext")
        self.finished(self.submit("printf ordinary"))

    def test_archive_failure_rolls_back_copy_and_delete_and_blocks_execution(self):
        job = self.finished(self.submit("printf kept"))
        original = self.op._db
        class FailArchiveDelete:
            def __getattr__(self, name):
                return getattr(original, name)
            def execute(self, sql, params=()):
                if sql.startswith("DELETE FROM jobs"):
                    raise sqlite3.OperationalError("simulated archive storage failure")
                return original.execute(sql, params)
        self.op._db = FailArchiveDelete()
        with self.assertRaises(LedgerError):
            self.op.clear(self.token)
        self.assertEqual(original.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)
        self.assertEqual(original.execute("SELECT COUNT(*) FROM archived_jobs").fetchone()[0], 0)
        self.assertIsNone(self.op.read(self.token, job["job_id"])["archived_at"])
        self.assertTrue(self.op.status(self.token)["storage_failed"])
        with self.assertRaises(LedgerError):
            self.submit("printf forbidden > new-effect", force=True)
        self.assertFalse((self.root / "new-effect").exists())

    def test_failed_process_cleanup_rejects_forced_replacement(self):
        job = self.submit("printf started > active; sleep 10", timeout_seconds=2)
        until = time.monotonic() + 1
        while not (self.root / "active").exists():
            self.assertLess(time.monotonic(), until)
            time.sleep(0.005)
        cleanup = self.op._cleanup
        def uncertain(proc):
            cleanup(proc)
            return False
        with patch.object(self.op, "_cleanup", uncertain):
            with self.assertRaises(PreemptionError):
                self.submit("printf forbidden > replacement", force=True)
        self.assertEqual(self.op.read(self.token, job["job_id"])["state"], "unknown")
        self.assertEqual(self.op.status(self.token)["retained_jobs"], 1)
        self.assertTrue(self.op.status(self.token)["blocked_unknown"])
        self.assertFalse((self.root / "replacement").exists())

    def test_force_serializes_admission_while_waiting_outside_state_lock(self):
        old = self.submit("sleep 10", timeout_seconds=2)
        joined, release = threading.Event(), threading.Event()
        original_join = self.op._active["thread"].join
        def paused_join(timeout=None):
            original_join(timeout)
            joined.set()
            if not release.wait(2):
                raise RuntimeError("test barrier timed out")
        self.op._active["thread"].join = paused_join
        results = {}
        def attempt(name, force):
            try:
                results[name] = self.submit("sleep 0.15; printf " + name, force=force)
            except Exception as exc:
                results[name] = exc
        first = threading.Thread(target=attempt, args=("first", True))
        normal = threading.Thread(target=attempt, args=("normal", False))
        second = threading.Thread(target=attempt, args=("second", True))
        threads = (first, normal, second)
        try:
            first.start()
            self.assertTrue(joined.wait(1))
            self.assertEqual(self.op.read(self.token, old["job_id"])["state"], "cancelled")
            self.assertFalse(self.op.status(self.token)["busy"])
            normal.start()
            second.start()
            time.sleep(0.04)
            self.assertEqual(results, {})
            self.assertEqual(self.op.status(self.token)["retained_jobs"], 1)
        finally:
            release.set()
            for thread in threads:
                if thread.ident is not None:
                    thread.join(2)
                    self.assertFalse(thread.is_alive())
        self.assertIsInstance(results["first"], dict)
        self.assertIsInstance(results["second"], dict)
        self.assertIsInstance(results["normal"], BusyError)
        self.finished(results["first"])
        self.finished(results["second"])
        receipts = [self.op.read(self.token, result["job_id"])
                    for result in (old, results["first"], results["second"])]
        self.assertLessEqual(receipts[0]["finished_at"], receipts[1]["created_at"])
        self.assertLessEqual(receipts[1]["finished_at"], receipts[2]["created_at"])

    def test_close_during_force_join_cannot_start_a_new_command(self):
        self.submit("sleep 10", timeout_seconds=2)
        joined, release = threading.Event(), threading.Event()
        original_join = self.op._active["thread"].join
        def paused_join(timeout=None):
            original_join(timeout)
            joined.set()
            release.wait(2)
        self.op._active["thread"].join = paused_join
        errors = []
        def forced():
            try:
                self.submit("printf forbidden > after-close", force=True)
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=forced)
        try:
            thread.start()
            self.assertTrue(joined.wait(1))
            self.op.close()
        finally:
            release.set()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], RuntimeError)
        self.assertEqual(str(errors[0]), "operator closed")
        self.assertFalse((self.root / "after-close").exists())
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)

    def test_archive_schema_migration_preserves_original_job_columns_and_rows(self):
        job = self.finished(self.submit("printf legacy"))
        self.op.close()
        with sqlite3.connect(self.db) as db:
            db.execute("DROP TABLE archived_jobs")
            db.execute("DROP TABLE job_admin")
            columns = db.execute("PRAGMA table_info(jobs)").fetchall()
            rows = db.execute("SELECT * FROM jobs").fetchall()
        self.op = HostOperator(self.db, self.root, self.token, max_timeout_seconds=2)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("PRAGMA table_info(jobs)").fetchall(), columns)
            self.assertEqual(db.execute("SELECT * FROM jobs").fetchall(), rows)
        self.assertEqual(self.op.read(self.token, job["job_id"])["output"], "legacy")
        self.assertEqual(self.op.status(self.token)["archived_jobs"], 0)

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
            def rollback(self):
                return original.rollback()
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
