"""Bounded POSIX owned-worker watchdog. Trusted in-process callers only."""
from __future__ import annotations

import dataclasses
import datetime
import json
import math
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import threading
import time
import uuid


@dataclasses.dataclass(frozen=True)
class Policy:
    wall_seconds: float = 2.0
    heartbeat_seconds: float = 0.5
    progress_seconds: float = 1.0
    terminate_grace_seconds: float = 0.05
    output_bytes: int = 8192
    retain_output: bool = False

    def validate(self):
        for name in ("wall_seconds", "heartbeat_seconds", "progress_seconds"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("invalid duration")
            if not math.isfinite(value) or not 0.01 <= value <= 86400:
                raise ValueError("invalid duration")
        if max(self.heartbeat_seconds, self.progress_seconds) > self.wall_seconds:
            raise ValueError("idle duration exceeds wall deadline")
        g = self.terminate_grace_seconds
        if isinstance(g, bool) or not isinstance(g, (int, float)) or not math.isfinite(g) or not 0 <= g <= 1:
            raise ValueError("invalid termination grace")
        if isinstance(self.output_bytes, bool) or not isinstance(self.output_bytes, int) or not 1 <= self.output_bytes <= 1048576:
            raise ValueError("invalid output bound")
        if type(self.retain_output) is not bool:
            raise ValueError("invalid retention flag")


@dataclasses.dataclass(frozen=True)
class AuditContext:
    """Trusted reference-only input; this neither authenticates nor grants authority."""

    request_id: str
    request_digest: str
    authority_ref: str
    context_digest: str


def _audit_context_record(context):
    if context is None:
        return {"status": "unbound", "links": None, "verification": "not_performed"}
    if type(context) is not AuditContext:
        raise ValueError("invalid audit context type")
    # Copy primitives once; never serialize arbitrary caller objects or live metadata.
    links = {"request_id": context.request_id, "request_digest": context.request_digest,
             "authority_ref": context.authority_ref, "context_digest": context.context_digest}
    if any(type(value) is not str for value in links.values()):
        raise ValueError("audit links must be strings")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}", links["request_id"]):
        raise ValueError("invalid opaque request reference")
    for name in ("request_digest", "context_digest"):
        if not re.fullmatch(r"[0-9a-f]{64}", links[name]):
            raise ValueError("invalid audit digest")
    authority = links["authority_ref"]
    if len(authority) > 71:
        raise ValueError("authority reference exceeds bound")
    if authority.startswith("urn:uuid:"):
        _identifier(authority[len("urn:uuid:"):])
    elif not re.fullmatch(r"sha256:[0-9a-f]{64}", authority):
        raise ValueError("invalid authority reference")
    return {"status": "references_bound", "links": links, "verification": "not_performed"}


def _identifier(value):
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError("identifier must be canonical UUID")


def _private_directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("state root must be owned directory mode 0700")


def _write_receipt(directory, value):
    temporary = directory / "receipt.next"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, directory / "receipt.json")
        dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        if temporary.exists():
            temporary.unlink()


def run_worker(argv, *, policy, state_root, run_id, attempt_id, cancel=None, audit_context=None):
    """Run a trusted fixed argv in a new session; never accepts model tool args.

    Requires waitid/WNOWAIT and exclusive ownership of the child's wait status.
    The caller must protect state/code from workers in its real deployment.
    """
    policy.validate()
    _identifier(run_id)
    _identifier(attempt_id)
    audit_context_record = _audit_context_record(audit_context)
    if not hasattr(os, "WNOWAIT") or not hasattr(os, "waitid"):
        raise RuntimeError("POSIX waitid/WNOWAIT required")
    if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        raise ValueError("exclusive child wait ownership required")
    if not isinstance(argv, (tuple, list)) or not argv or not all(isinstance(a, str) and "\0" not in a for a in argv):
        raise ValueError("invalid trusted argv")
    if not os.path.isabs(argv[0]):
        raise ValueError("trusted executable must be absolute")
    root = Path(state_root)
    _private_directory(root)
    directory = root / attempt_id
    directory.mkdir(mode=0o700)  # Existing attempts are never silently replayed.
    parent_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(parent_fd)
    finally:
        os.close(parent_fd)
    audit_fd = os.open(directory / "lifecycle.jsonl", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    audit = os.fdopen(audit_fd, "w")
    artifact = None
    if policy.retain_output:
        fd = os.open(directory / "output.untrusted.bin", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        artifact = os.fdopen(fd, "wb")
    started = time.monotonic()
    receipt = {
        "schema": "owned-worker-receipt/1", "run_id": run_id, "attempt_id": attempt_id,
        "audit_context": audit_context_record,
        "started_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "state": "admitting", "reason": None, "elapsed_seconds": 0.0,
        "worker_pid": None, "exit_code": None, "last_heartbeat_seconds": None,
        "last_claimed_progress_seconds": None, "heartbeats": 0,
        "claimed_progress_events": 0, "progress_verified": False,
        "output_observed_bytes": 0, "output_retained_bytes": 0,
        "output_truncated": False, "policy": dataclasses.asdict(policy),
        "cleanup": "not_started", "audit_complete": True,
        "effect_outcome": "not_assessed", "product_acceptance": "not_assessed",
    }
    events = 0

    def event(kind):
        nonlocal events
        events += 1
        if events > 12:
            raise RuntimeError("lifecycle event bound")
        try:
            audit.write(json.dumps({"event": kind, "run_id": run_id, "attempt_id": attempt_id,
                                    "audit_context": audit_context_record,
                                    "elapsed_seconds": round(time.monotonic() - started, 6)}) + "\n")
            audit.flush()
            os.fsync(audit.fileno())
        except (OSError, ValueError):
            receipt["audit_complete"] = False

    def output(data):
        remaining = max(0, policy.output_bytes - receipt["output_observed_bytes"])
        kept = data[:remaining]
        receipt["output_observed_bytes"] += len(data)
        if artifact is not None:
            artifact.write(kept)
            receipt["output_retained_bytes"] += len(kept)
        if len(data) > remaining:
            receipt["output_truncated"] = True
            return "output_limit"
        return None

    child = None
    read_fd = write_fd = None
    selector = selectors.DefaultSelector()
    heartbeat = progress = started
    telemetry = b""
    reason = None
    wait_owned = True
    deadline_done = threading.Event()
    deadline_fired = threading.Event()
    ownership_lock = threading.Lock()
    watchdog = None
    deadline_signal_failed = threading.Event()

    def enforce_deadline():
        if not deadline_done.wait(max(0, started + policy.wall_seconds - time.monotonic())):
            with ownership_lock:
                if not deadline_done.is_set() and wait_owned:
                    deadline_fired.set()
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    except OSError:
                        deadline_signal_failed.set()
    _write_receipt(directory, receipt)
    event("admitted")
    try:
        if not receipt["audit_complete"]:
            reason = "audit_failed"
        elif cancel is not None and cancel.is_set():
            reason = "cancelled"
        else:
            read_fd, write_fd = os.pipe()
            child = subprocess.Popen(
                list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, start_new_session=True, pass_fds=(write_fd,),
                env={"PATH": os.defpath, "LANG": "C.UTF-8", "SUPERVISOR_FD": str(write_fd)},
                close_fds=True,
            )
            os.close(write_fd)
            write_fd = None
            watchdog = threading.Thread(target=enforce_deadline, daemon=True)
            watchdog.start()
            receipt.update(state="running", worker_pid=child.pid)
            _write_receipt(directory, receipt)
            event("spawned")
            if not receipt["audit_complete"]:
                reason = "audit_failed"
            for stream, kind in ((child.stdout, "output"), (child.stderr, "output"), (read_fd, "telemetry")):
                os.set_blocking(stream if isinstance(stream, int) else stream.fileno(), False)
                selector.register(stream, selectors.EVENT_READ, kind)
            next_checkpoint = started + 0.1
            while reason is None:
                now = time.monotonic()
                # Wall time always wins; heartbeat/progress never extend it.
                if now - started >= policy.wall_seconds:
                    reason = "wall_timeout"
                    break
                if cancel is not None and cancel.is_set():
                    reason = "cancelled"
                    break
                if now - heartbeat >= policy.heartbeat_seconds:
                    reason = "heartbeat_stall"
                    break
                if now - progress >= policy.progress_seconds:
                    reason = "progress_stall"
                    break
                try:
                    exited = os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                except ChildProcessError:
                    wait_owned = False
                    reason = "wait_ownership_lost"
                    break
                timeout = min(0.01, policy.wall_seconds - (now-started),
                              policy.heartbeat_seconds - (now-heartbeat),
                              policy.progress_seconds - (now-progress))
                for key, _ in selector.select(max(0, timeout)):
                    fd = key.fileobj if isinstance(key.fileobj, int) else key.fileobj.fileno()
                    try:
                        data = os.read(fd, 4096)
                    except BlockingIOError:
                        continue
                    if not data:
                        selector.unregister(key.fileobj)
                        continue
                    if key.data == "output":
                        reason = output(data) or reason
                    else:
                        telemetry += data
                        lines = telemetry.split(b"\n")
                        telemetry = lines.pop()
                        if len(telemetry) > 8:
                            reason = "telemetry_invalid"
                        for line in lines:
                            received = time.monotonic()
                            if line == b"H":
                                heartbeat = received
                                receipt["heartbeats"] += 1
                                receipt["last_heartbeat_seconds"] = round(received-started, 6)
                            elif line == b"P":
                                progress = received
                                receipt["claimed_progress_events"] += 1
                                receipt["last_claimed_progress_seconds"] = round(received-started, 6)
                            else:
                                reason = "telemetry_invalid"
                        # Finite traffic and work per selector iteration.
                        if receipt["heartbeats"] + receipt["claimed_progress_events"] > 100000:
                            reason = "telemetry_limit"
                if exited is not None and reason is None:
                    reason = "exit"
                if reason is None and time.monotonic() >= next_checkpoint:
                    receipt["elapsed_seconds"] = round(time.monotonic()-started, 6)
                    if artifact is not None:
                        artifact.flush()
                    _write_receipt(directory, receipt)
                    next_checkpoint = time.monotonic() + 0.1
    except (OSError, subprocess.SubprocessError):
        reason = "launch_failed" if child is None else "supervisor_error"
    finally:
        receipt["reason"] = reason or "supervisor_error"
        if child is not None and wait_owned:
            # Never reap before signalling: the unreaped owned PID cannot be reused.
            # A child that escapes this session is outside this prototype's boundary.
            group_signal_failed = False
            try:
                if time.monotonic()-started >= policy.wall_seconds:
                    os.killpg(child.pid, signal.SIGKILL)
                else:
                    os.killpg(child.pid, signal.SIGTERM)
                    stop_at = min(started + policy.wall_seconds,
                                  time.monotonic() + policy.terminate_grace_seconds)
                    while time.monotonic() < stop_at:
                        time.sleep(max(0, min(0.005, stop_at-time.monotonic())))
                    os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError:
                group_signal_failed = True
            try:
                with ownership_lock:
                    receipt["exit_code"] = child.wait(timeout=0.3)
                    receipt["cleanup"] = ("group_signal_failed_unknown" if group_signal_failed
                                          else "direct_child_reaped_group_signalled")
                    deadline_done.set()
            except subprocess.TimeoutExpired:
                receipt["cleanup"] = "reap_timeout_unknown"
        elif child is not None:
            receipt["cleanup"] = "ownership_lost_unknown_no_signal"
        deadline_done.set()
        if watchdog is not None:
            watchdog.join(timeout=0.5)
        if deadline_fired.is_set():
            receipt["reason"] = "wall_timeout"
        if deadline_signal_failed.is_set():
            receipt["cleanup"] = "deadline_signal_failed_unknown"
        # Drain bounded chunks after group retirement; do not wait on escaped writers.
        for key in list(selector.get_map().values()):
            if key.data != "output":
                continue
            fd = key.fileobj.fileno()
            for _ in range(260):  # At most bounded output cap plus a read per stream.
                try:
                    data = os.read(fd, 4096)
                except BlockingIOError:
                    break
                if not data:
                    break
                overflow = output(data)
                if overflow:
                    if receipt["reason"] == "exit":
                        receipt["reason"] = overflow
                    break
        selector.close()
        for fd in (read_fd, write_fd):
            if fd is not None:
                os.close(fd)
        if child is not None:
            child.stdout.close()
            child.stderr.close()
        if artifact is not None:
            artifact.flush()
            os.fsync(artifact.fileno())
            artifact.close()
        reason = receipt["reason"]
        if receipt["cleanup"].endswith("unknown") or "unknown_" in receipt["cleanup"]:
            receipt["state"] = "unknown"
        elif reason == "exit":
            receipt["state"] = "succeeded" if receipt["exit_code"] == 0 else "failed"
        elif reason == "cancelled":
            receipt["state"] = "cancelled"
        elif reason == "wall_timeout":
            receipt["state"] = "timed_out"
        elif reason in ("heartbeat_stall", "progress_stall"):
            receipt["state"] = "stalled"
        else:
            receipt["state"] = "failed"
        receipt["elapsed_seconds"] = round(time.monotonic()-started, 6)
        receipt["finished_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        event("stop_requested")
        event("finished")
        if not receipt["audit_complete"]:
            receipt["state"] = "unknown"
        try:
            _write_receipt(directory, receipt)
        except OSError:
            raise RuntimeError("final receipt unavailable; reconcile attempt before retry") from None
        finally:
            audit.close()
    return receipt
