"""Single-identity, local POSIX command runner; preview, not a security sandbox.

The trusted adapter supplies the principal, fixed OS identity, shell, environment,
and working-directory root. Commands retain all powers of that OS account.
Working-directory validation is convenience, not filesystem confinement. Process
group cleanup is best effort: a command can deliberately detach descendants.
Output is private and bounded, but may contain secrets; no redaction is promised.
"""
from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import selectors
import signal
import sqlite3
import stat
import subprocess
import threading
import time
import uuid


class CapacityFullError(RuntimeError):
    """The owner's explicitly configured retained-receipt limit was reached."""


class HostOperator:
    def __init__(self, db_path, cwd_root, principal, *, shell="/bin/sh", env=None,
                 max_timeout_seconds=30, max_output_bytes=16384, max_jobs=0):
        self.root = Path(cwd_root).resolve(strict=True)
        if not self.root.is_dir() or principal is None:
            raise ValueError("directory root and principal required")
        self.shell = str(Path(shell).resolve(strict=True))
        self.env = dict({"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"} if env is None else env)
        if any(not isinstance(k, str) or not isinstance(v, str) or "\0" in k + v
               or "=" in k for k, v in self.env.items()):
            raise ValueError("invalid configured environment")
        if (isinstance(max_timeout_seconds, bool) or not isinstance(max_timeout_seconds, (int, float))
                or not math.isfinite(max_timeout_seconds) or max_timeout_seconds <= 0):
            raise ValueError("invalid timeout ceiling")
        if (type(max_output_bytes) is not int or max_output_bytes <= 0
                or type(max_jobs) is not int or max_jobs < 0):
            raise ValueError("invalid retention ceilings")
        self.max_timeout = max_timeout_seconds
        self.max_output = max_output_bytes
        self.max_jobs = max_jobs
        self._principal = principal
        self._lock = threading.RLock()
        self._active = None
        self._closed = False
        self._storage_failed = False
        self._failed_job = None
        path = Path(db_path).absolute()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        parent_stat = path.parent.lstat()
        if (not stat.S_ISDIR(parent_stat.st_mode) or parent_stat.st_uid != os.geteuid()
                or parent_stat.st_mode & 0o077):
            raise ValueError("state directory must be private, owned, and not a symlink")
        self._lock_fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(self._lock_fd).st_mode):
                raise ValueError("lock must be a regular file")
            fcntl.flock(self._lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            os.fchmod(fd, 0o600)
            os.close(fd)
            self._db = sqlite3.connect(path, check_same_thread=False)
            self._db.row_factory = sqlite3.Row
            self._db.execute("PRAGMA synchronous=FULL")
            self._db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
                request_hash TEXT NOT NULL, command_sha256 TEXT NOT NULL,
                cwd TEXT NOT NULL, timeout_seconds REAL NOT NULL,
                output_limit_bytes INTEGER NOT NULL, state TEXT NOT NULL,
                created_at REAL NOT NULL, started_at REAL, finished_at REAL,
                exit_code INTEGER, output TEXT NOT NULL DEFAULT '',
                truncated INTEGER NOT NULL DEFAULT 0,
                cancel_requested INTEGER NOT NULL DEFAULT 0, reason TEXT)""")
            self._db.execute("UPDATE jobs SET state='unknown', finished_at=?, reason='restart_uncertain' WHERE state='running'", (time.time(),))
            self._db.commit()
        except BaseException:
            if hasattr(self, "_db"):
                self._db.close()
            os.close(self._lock_fd)
            raise

    def _authorize(self, principal):
        allowed = (isinstance(principal, str) and hmac.compare_digest(principal.encode(), self._principal.encode())
                   if isinstance(self._principal, str) else principal is self._principal)
        if not allowed:
            raise PermissionError("operator principal required")
        if self._closed:
            raise RuntimeError("operator closed")

    def _receipt(self, row):
        if row is None:
            raise ValueError("unknown job")
        receipt = dict(row)
        receipt.pop("request_hash")
        receipt["truncated"] = bool(receipt["truncated"])
        receipt["cancel_requested"] = bool(receipt["cancel_requested"])
        if receipt["job_id"] == self._failed_job:
            receipt.update(state="unknown", reason="ledger_write_uncertain")
        return receipt

    def _write(self, sql, params, job_id=None):
        try:
            self._db.execute(sql, params)
            self._db.commit()
        except sqlite3.Error:
            self._storage_failed = True
            self._failed_job = job_id
            raise RuntimeError("ledger write uncertain; operator blocked") from None

    def status(self, principal):
        with self._lock:
            self._authorize(principal)
            retained = self._db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            return {"busy": self._active is not None,
                    "blocked_unknown": self._storage_failed or bool(self._db.execute("SELECT 1 FROM jobs WHERE state='unknown' LIMIT 1").fetchone()),
                    "retained_jobs": retained,
                    "max_jobs": self.max_jobs,
                    "retention_unlimited": self.max_jobs == 0,
                    "capacity_full": self.max_jobs > 0 and retained >= self.max_jobs}

    def submit(self, principal, request_id, command, *, cwd=".",
               timeout_seconds=10, output_limit_bytes=4096):
        with self._lock:
            self._authorize(principal)
            try:
                request_id = str(uuid.UUID(request_id))
            except (ValueError, TypeError, AttributeError):
                raise ValueError("request_id must be a UUID") from None
            if not isinstance(command, str) or not command.strip() or len(command.encode()) > 8192 or "\0" in command:
                raise ValueError("command must be nonempty UTF-8 text within 8192 bytes")
            if (isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float))
                    or not math.isfinite(timeout_seconds) or not 0 < timeout_seconds <= self.max_timeout):
                raise ValueError("timeout outside configured ceiling")
            if type(output_limit_bytes) is not int or not 0 < output_limit_bytes <= self.max_output:
                raise ValueError("output limit outside configured ceiling")
            if not isinstance(cwd, str) or len(cwd.encode()) > 1024 or Path(cwd).is_absolute():
                raise ValueError("cwd must be a relative directory")
            directory = (self.root / cwd).resolve(strict=False)
            if not directory.is_relative_to(self.root):
                raise ValueError("cwd outside configured root")
            relative = str(directory.relative_to(self.root))
            canonical = json.dumps({"command": command, "cwd": relative,
                                    "timeout": float(timeout_seconds), "output": output_limit_bytes,
                                    "root": str(self.root), "shell": self.shell, "env": self.env},
                                   sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            digest = hashlib.sha256(canonical).hexdigest()
            old = self._db.execute("SELECT * FROM jobs WHERE request_id=?", (request_id,)).fetchone()
            if old:
                if old["request_hash"] != digest:
                    raise ValueError("request_id conflicts with an earlier payload")
                return self._receipt(old)
            if not directory.is_dir():
                raise ValueError("cwd is not an existing directory")
            status = self.status(principal)
            if status["busy"] or status["blocked_unknown"]:
                raise RuntimeError("operator busy or restart uncertain")
            if status["capacity_full"]:
                raise CapacityFullError("request ledger full")
            job_id = str(uuid.uuid4())
            self._write("""INSERT INTO jobs
                (job_id,request_id,request_hash,command_sha256,cwd,timeout_seconds,
                 output_limit_bytes,state,created_at) VALUES (?,?,?,?,?,?,?,'running',?)""",
                (job_id, request_id, digest, hashlib.sha256(command.encode()).hexdigest(),
                 relative, timeout_seconds, output_limit_bytes, time.time()), job_id)
            cancel = threading.Event()
            thread = threading.Thread(target=self._run, args=(job_id, command, str(directory),
                                      timeout_seconds, output_limit_bytes, cancel), daemon=True)
            self._active = {"job_id": job_id, "cancel": cancel, "thread": thread}
            try:
                thread.start()
            except BaseException:
                self._write("UPDATE jobs SET state='failed',finished_at=?,reason='thread_start_failed' WHERE job_id=?", (time.time(), job_id), job_id)
                self._active = None
                raise
            return self.read(principal, job_id)

    def read(self, principal, job_id):
        with self._lock:
            self._authorize(principal)
            return self._receipt(self._db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone())

    def cancel(self, principal, job_id):
        with self._lock:
            self._authorize(principal)
            receipt = self.read(principal, job_id)
            if self._active and self._active["job_id"] == job_id:
                try:
                    self._write("UPDATE jobs SET cancel_requested=1 WHERE job_id=?", (job_id,), job_id)
                finally:
                    self._active["cancel"].set()
                return self.read(principal, job_id)
            return receipt

    @staticmethod
    def _cleanup(proc):
        if proc is None:
            return True
        # Keep the leader unreaped until the final signal. Reaping first permits
        # PID/process-group reuse and could target an unrelated process group.
        try:
            os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    pass
                if sig == signal.SIGTERM:
                    time.sleep(0.02)
            proc.wait(timeout=0.2)
            return True
        except (ChildProcessError, OSError, subprocess.TimeoutExpired):
            return False

    def _run(self, job_id, command, directory, timeout, limit, cancel):
        proc = None
        data = bytearray()
        truncated = False
        state, reason = "failed", None
        started = time.monotonic()
        try:
            with self._lock:
                self._write("UPDATE jobs SET started_at=? WHERE job_id=?", (time.time(), job_id), job_id)
            if cancel.is_set():
                state = "cancelled"
            else:
                proc = subprocess.Popen([self.shell, "-c", command], cwd=directory,
                    env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
                os.set_blocking(proc.stdout.fileno(), False)
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    while True:
                        if cancel.is_set():
                            state = "cancelled"
                            break
                        if time.monotonic() - started >= timeout:
                            state = "timed_out"
                            break
                        for key, _ in selector.select(0.02):
                            try:
                                chunk = os.read(key.fd, 8192)
                            except BlockingIOError:
                                continue
                            if not chunk:
                                selector.unregister(key.fileobj)
                            else:
                                remaining = limit - len(data)
                                data.extend(chunk[:remaining])
                                truncated |= len(chunk) > remaining
                        exited = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                        if exited is not None and not selector.get_map():
                            state = "exited"
                            break
        except Exception as exc:
            reason = "execution_error:" + type(exc).__name__
        finally:
            if not self._cleanup(proc):
                state, reason = "unknown", "process_cleanup_uncertain"
            elif state == "exited":
                state = "succeeded" if proc.returncode == 0 else "failed"
            if proc and proc.stdout:
                proc.stdout.close()
            encoded = bytes(data).decode("utf-8", "replace").encode("utf-8")
            truncated |= len(encoded) > limit
            output = encoded[:limit].decode("utf-8", "ignore")
            with self._lock:
                try:
                    self._write("""UPDATE jobs SET state=?,finished_at=?,exit_code=?,
                        output=?,truncated=?,reason=? WHERE job_id=?""",
                        (state, time.time(), proc.returncode if proc else None,
                         output, int(truncated), reason, job_id), job_id)
                except RuntimeError:
                    # Leave the durable running row for restart reconciliation;
                    # the in-memory latch prevents new execution in this process.
                    pass
                finally:
                    self._active = None

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            active = self._active
            if active:
                active["cancel"].set()
        if active:
            active["thread"].join(timeout=2)
            if active["thread"].is_alive():
                self._closed = False
                raise RuntimeError("cleanup incomplete; instance remains locked")
        with self._lock:
            self._db.close()
            os.close(self._lock_fd)

