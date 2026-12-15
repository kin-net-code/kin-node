"""Narrow, deployment-pending adapter for OpenAI tunnel metadata management.

Only trusted startup configuration may construct TunnelCLIProvider. The caller
must enforce ownership and recovery-tunnel protection before get/delete. This
module does not create an OS privilege boundary, prove release provenance, or
provide upstream idempotency. An operator must install a verified official
binary at a protected path, pin its SHA-256, isolate the secret and broker from
workers, and keep the binary/secret paths protected against replacement.
This policy has no tenant scope: nonempty tenant_ids in responses are rejected.
Do not assume tenant associations are implied by an allowed organization or
workspace; any such live behavior needs an explicit bootstrap review.

The CLI is called without a shell, with a fixed endpoint, a minimal environment,
and a file reference instead of a literal key. Error output is never exposed.
Mutations are attempted once; uncertain outcomes require ledger reconciliation.

Verified upstream sources (no live tunnel API was called during development):
https://developers.openai.com/api/docs/guides/secure-mcp-tunnels
https://github.com/openai/tunnel-client/blob/master/docs/permissions.md
https://github.com/openai/tunnel-client/blob/master/docs/protocol.md
https://github.com/openai/tunnel-client/blob/master/cmd/client/admin/tunnels_command.go
https://github.com/openai/tunnel-client/blob/master/pkg/controlplane/admin/types.go
https://github.com/openai/tunnel-client/blob/master/pkg/controlplane/admin/tunnel_client.go
https://github.com/openai/tunnel-client/blob/master/pkg/config/admin.go
https://github.com/openai/tunnel-client/blob/master/pkg/runtimeconfig/residency.go

Current CLI --json success is a Tunnel object. A successful empty HTTP delete
body becomes {"id":"", "name":"", "description":""}. The adapter normalizes
that successful CLI result; it does not turn any 404 into deletion success.
CLI errors are {"error":{"message":..., "method":..., "path":...,
"status_code":..., "request_id":..., "code":..., "type":...,
"mitigation":...}}; only a fixed local classification is returned to callers.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import time
from dataclasses import dataclass
from typing import Callable, Mapping, Sequence


ENDPOINT = "https://api.openai.com"
TUNNEL_ID = re.compile(r"tunnel_(?:[a-z0-9]{4}_)?[a-z0-9]{32}\Z")
SCOPE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
MARKER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,191}\Z")
REQUEST_ID = re.compile(r"req_[A-Za-z0-9_-]{1,124}\Z")
_CODES = frozenset({
    "invalid_configuration", "binary_integrity", "secret_unavailable",
    "invalid_request", "scope_mismatch", "response_invalid",
    "response_foreign", "runner_start_failed", "runner_failed",
    "runner_timeout", "runner_output_limit", "upstream_unauthorized",
    "upstream_forbidden", "upstream_rate_limited", "upstream_not_found",
    "unsupported_delete", "upstream_rejected", "upstream_failed",
    "provider_error",
})


class ProviderError(RuntimeError):
    """Safe public error: a fixed code and a mutation-uncertainty flag only."""

    def __init__(self, code: str, *, outcome_unknown: bool = False):
        self.code = code if code in _CODES else "provider_error"
        self.outcome_unknown = bool(outcome_unknown)
        super().__init__(self.code)


@dataclass(frozen=True)
class RunResult:
    returncode: int
    stdout: bytes
    stderr: bytes = b""


class _RunnerFault(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _kill_process_group(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    finally:
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass


def _run_bounded(
    argv: Sequence[str], *, env: Mapping[str, str], timeout: float,
    output_limit: int,
) -> RunResult:
    """Linux/POSIX runner; bounds combined stdout/stderr while reading them."""
    failed = False
    try:
        process = subprocess.Popen(
            list(argv), shell=False, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/",
            env=dict(env), close_fds=True, start_new_session=True,
        )
    except (OSError, ValueError):
        failed = True
    if failed:
        raise _RunnerFault("runner_start_failed")

    deadline = time.monotonic() + timeout
    selector = selectors.DefaultSelector()
    chunks: dict[str, list[bytes]] = {"stdout": [], "stderr": []}
    total = 0
    fault = None
    try:
        for label in chunks:
            stream = getattr(process, label)
            selector.register(stream, selectors.EVENT_READ, label)
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                fault = "runner_timeout"
                break
            for key, _ in selector.select(min(remaining, 0.1)):
                block = os.read(key.fd, min(8192, output_limit - total + 1))
                if not block:
                    selector.unregister(key.fileobj)
                    continue
                total += len(block)
                if total > output_limit:
                    fault = "runner_output_limit"
                    break
                chunks[key.data].append(block)
            if fault:
                break
        if not fault:
            try:
                process.wait(timeout=max(0.001, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                fault = "runner_timeout"
    except Exception:
        fault = "runner_failed"
    finally:
        if fault:
            _kill_process_group(process)
        selector.close()
        for label in chunks:
            getattr(process, label).close()
    if fault:
        raise _RunnerFault(fault)
    return RunResult(process.returncode, b"".join(chunks["stdout"]),
                     b"".join(chunks["stderr"]))


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError("non-JSON constant")


def _decode_json(raw: bytes) -> dict | None:
    try:
        value = json.loads(raw.decode("utf-8"),
                           object_pairs_hook=_unique_json_object,
                           parse_constant=_reject_json_constant)
        if isinstance(value, dict):
            return value
    except (ValueError, UnicodeError, RecursionError):
        pass
    return None


def _scope_ids(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, (list, tuple)) or len(value) > 32:
        return None
    if any(not isinstance(x, str) or not SCOPE_ID.fullmatch(x) for x in value):
        return None
    if len(set(value)) != len(value):
        return None
    return tuple(sorted(value))


class TunnelCLIProvider:
    """An operator-configured provider; never accept constructor input from tools.

    A test runner has the same keyword contract as _run_bounded and returns a
    RunResult. The real runner is used only when no runner is injected. No
    retries occur in either mode. Files are checked again before every call.
    """

    def __init__(
        self, binary_path: str | Path, binary_sha256: str,
        admin_key_file: str | Path, organization_ids: Sequence[str],
        workspace_ids: Sequence[str], *, runner: Callable | None = None,
        timeout_seconds: float = 35.0, output_limit_bytes: int = 65536,
    ):
        self._binary_path = Path(binary_path)
        self._admin_key_file = Path(admin_key_file)
        self._digest = binary_sha256
        self._orgs = _scope_ids(organization_ids)
        self._workspaces = _scope_ids(workspace_ids)
        self._runner = runner or _run_bounded
        self._timeout = timeout_seconds
        self._output_limit = output_limit_bytes
        if (
            not isinstance(binary_sha256, str)
            or not re.fullmatch(r"[a-f0-9]{64}", binary_sha256)
            or not self._binary_path.is_absolute()
            or not self._admin_key_file.is_absolute()
            or ".." in self._binary_path.parts
            or ".." in self._admin_key_file.parts
            or self._orgs is None or self._workspaces is None
            or not (self._orgs or self._workspaces)
            or not callable(self._runner)
            or type(timeout_seconds) not in (int, float)
            or not 0 < timeout_seconds <= 60
            or type(output_limit_bytes) is not int
            or not 1024 <= output_limit_bytes <= 262144
        ):
            raise ProviderError("invalid_configuration")
        self._preflight()

    def _preflight(self) -> None:
        valid_binary = False
        try:
            info = self._binary_path.lstat()
            if (stat.S_ISREG(info.st_mode) and info.st_mode & 0o111
                    and not info.st_mode & 0o022
                    and self._binary_path.resolve() == self._binary_path):
                with self._binary_path.open("rb") as binary:
                    digest = hashlib.file_digest(binary, "sha256").hexdigest()
                valid_binary = digest == self._digest
        except (OSError, ValueError):
            pass
        if not valid_binary:
            raise ProviderError("binary_integrity")

        valid_secret = False
        try:
            info = self._admin_key_file.lstat()
            valid_secret = (
                stat.S_ISREG(info.st_mode) and not info.st_mode & 0o077
                and info.st_mode & stat.S_IRUSR and info.st_size > 0
                and self._admin_key_file.resolve() == self._admin_key_file
            )
        except (OSError, ValueError):
            pass
        if not valid_secret:
            raise ProviderError("secret_unavailable")

    def _execute(self, operation: str, arguments: list[str]) -> dict:
        self._preflight()
        mutating = operation in {"create", "delete"}
        argv = [str(self._binary_path), "admin", "--json", "--admin-key",
                "file:" + str(self._admin_key_file),
                "--control-plane.base-url", ENDPOINT,
                "tunnels", operation, *arguments]
        # Do not inherit proxy, endpoint, key, profile, or loader overrides.
        env = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"}
        fault = None
        try:
            result = self._runner(argv, env=env, timeout=self._timeout,
                                  output_limit=self._output_limit)
        except _RunnerFault as exc:
            fault = exc.code
        except subprocess.TimeoutExpired:
            fault = "runner_timeout"
        except Exception:
            fault = "runner_failed"
        # Raise outside except, so raw exception context cannot expose secrets.
        if fault:
            raise ProviderError(fault, outcome_unknown=mutating)
        if (not isinstance(result, RunResult) or type(result.returncode) is not int
                or not isinstance(result.stdout, bytes)
                or not isinstance(result.stderr, bytes)):
            raise ProviderError("response_invalid", outcome_unknown=mutating)
        if len(result.stdout) + len(result.stderr) > self._output_limit:
            raise ProviderError("runner_output_limit", outcome_unknown=mutating)
        payload = _decode_json(result.stdout)
        if payload is None:
            raise ProviderError("response_invalid", outcome_unknown=mutating)
        if result.returncode != 0:
            self._raise_cli_error(payload, operation, arguments, mutating)
        if "error" in payload:
            raise ProviderError("response_invalid", outcome_unknown=mutating)
        return payload

    @staticmethod
    def _raise_cli_error(payload: dict, operation: str,
                         arguments: list[str], mutating: bool) -> None:
        error = payload.get("error")
        method = {"create": "POST", "get": "GET", "delete": "DELETE"}[operation]
        path = "/v1/tunnels" + ("" if operation == "create" else "/" + arguments[0])
        if (not isinstance(error, dict) or error.get("method") != method
                or error.get("path") != path
                or type(error.get("status_code")) is not int):
            raise ProviderError("upstream_failed", outcome_unknown=mutating)
        status = error["status_code"]
        message = error.get("message", "")
        if (operation == "delete" and status == 404 and isinstance(message, str)
                and ("delete is not exposed on this control-plane base URL" in message
                     or "Invalid URL" in message)):
            raise ProviderError("unsupported_delete")
        code = {401: "upstream_unauthorized", 403: "upstream_forbidden",
                404: "upstream_not_found", 429: "upstream_rate_limited"}.get(status)
        if code:
            raise ProviderError(code)
        if status in {400, 409, 422}:
            raise ProviderError("upstream_rejected")
        raise ProviderError("upstream_failed", outcome_unknown=mutating)

    @staticmethod
    def _tunnel_id(value: object) -> str:
        if not isinstance(value, str) or not TUNNEL_ID.fullmatch(value):
            raise ProviderError("invalid_request")
        return value

    def _record(self, value: dict, *, expected_id: str | None = None,
                marker: str | None = None, mutating: bool = False) -> dict:
        self._tenant_scope(value, mutating)
        tunnel_id = value.get("id")
        if not isinstance(tunnel_id, str) or not TUNNEL_ID.fullmatch(tunnel_id):
            raise ProviderError("response_invalid", outcome_unknown=mutating)
        if expected_id is not None and tunnel_id != expected_id:
            raise ProviderError("response_foreign", outcome_unknown=mutating)
        orgs = _scope_ids(value.get("organization_ids", []))
        workspaces = _scope_ids(value.get("workspace_ids", []))
        if orgs != self._orgs or workspaces != self._workspaces:
            raise ProviderError("response_foreign", outcome_unknown=mutating)
        for field, limit in (("name", 512), ("description", 4096)):
            text = value.get(field)
            if not isinstance(text, str) or len(text) > limit or "\x00" in text:
                raise ProviderError("response_invalid", outcome_unknown=mutating)
            if marker is not None and text != marker:
                raise ProviderError("response_foreign", outcome_unknown=mutating)
        output = {"id": tunnel_id, "name": value["name"],
                  "description": value["description"],
                  "organization_ids": list(orgs), "workspace_ids": list(workspaces)}
        self._request_id(value, output, mutating)
        return output

    @staticmethod
    def _tenant_scope(value: dict, mutating: bool) -> None:
        if "tenant_ids" not in value:
            return
        tenants = value["tenant_ids"]
        if type(tenants) is not list:
            raise ProviderError("response_invalid", outcome_unknown=mutating)
        if tenants:
            raise ProviderError("response_foreign", outcome_unknown=mutating)

    @staticmethod
    def _request_id(value: dict, output: dict, mutating: bool) -> None:
        if "request_id" in value:
            request_id = value["request_id"]
            if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
                raise ProviderError("response_invalid", outcome_unknown=mutating)
            output["request_id"] = request_id

    def create(self, scope: dict, marker: str | None = None) -> dict:
        """Create once. Accept create(scope, marker) or a scope containing marker."""
        if not isinstance(scope, dict):
            raise ProviderError("invalid_request")
        supplied_marker = scope.get("marker")
        if marker is None:
            marker = supplied_marker
        if (set(scope) - {"organization_ids", "workspace_ids", "marker"}
                or supplied_marker is not None and supplied_marker != marker
                or not isinstance(marker, str) or not MARKER.fullmatch(marker)):
            raise ProviderError("invalid_request")
        if (_scope_ids(scope.get("organization_ids")) != self._orgs
                or _scope_ids(scope.get("workspace_ids")) != self._workspaces):
            raise ProviderError("scope_mismatch")
        args = ["--name", marker, "--description", marker]
        for organization in self._orgs:
            args.extend(["--organization-id", organization])
        for workspace in self._workspaces:
            args.extend(["--workspace-id", workspace])
        payload = self._execute("create", args)
        return self._record(payload, marker=marker, mutating=True)

    def get(self, tunnel_id: str) -> dict:
        tunnel_id = self._tunnel_id(tunnel_id)
        return self._record(self._execute("get", [tunnel_id]), expected_id=tunnel_id)

    def delete(self, tunnel_id: str) -> dict:
        tunnel_id = self._tunnel_id(tunnel_id)
        payload = self._execute("delete", [tunnel_id, "--confirm"])
        self._tenant_scope(payload, True)
        returned_id = payload.get("id")
        if returned_id not in (tunnel_id, ""):
            raise ProviderError("response_foreign", outcome_unknown=True)
        if "deleted" in payload and payload["deleted"] is not True:
            raise ProviderError("response_invalid", outcome_unknown=True)
        for field in ("name", "description"):
            if not isinstance(payload.get(field), str):
                raise ProviderError("response_invalid", outcome_unknown=True)
        if returned_id == "" and (payload["name"] or payload["description"]
                                   or payload.get("organization_ids")
                                   or payload.get("workspace_ids")):
            raise ProviderError("response_invalid", outcome_unknown=True)
        for field, configured in (("organization_ids", self._orgs),
                                  ("workspace_ids", self._workspaces)):
            if field in payload and _scope_ids(payload[field]) != configured:
                raise ProviderError("response_foreign", outcome_unknown=True)
        result = {"id": tunnel_id, "deleted": True}
        self._request_id(payload, result, True)
        return result
