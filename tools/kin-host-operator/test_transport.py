"""Focused tests of exact staged Pioneer sources with the repaired component.

All socket operations below are in-memory doubles. No installed path is read,
no command is submitted to a real operator, and no service is contacted.
"""
from contextlib import ExitStack
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
import types
import unittest
from unittest import mock

from transport_patch import patch_bridge

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "fixtures/pioneer-transport"
COMPONENT = ROOT
REQUEST_ID = "c3281c26-3dbb-4fce-a4c6-7e89ada201a9"


class FakeOperator:
    def __init__(self):
        self.calls = []
        self.error = None

    def submit(self, principal, request_id, command, **kwargs):
        self.calls.append(("submit", principal, request_id, command, kwargs))
        if self.error:
            raise self.error
        return {"job_id": REQUEST_ID, "request_id": request_id,
                "command_sha256": hashlib.sha256(command.encode()).hexdigest(),
                "state": "succeeded", "output": "", "force_requested": kwargs.get("force", False)}

    def clear(self, principal):
        self.calls.append(("clear", principal))
        if self.error:
            raise self.error
        return {"archived_count": 2, "retained_jobs": 0, "archived_jobs": 2}

    def status(self, principal):
        self.calls.append(("status", principal))
        return {"busy": False}


class MemoryConnection:
    def __init__(self, incoming=b""):
        self.incoming = incoming
        self.sent = b""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def settimeout(self, value):
        self.timeout = value

    def getsockopt(self, *_):
        return struct.pack("3i", 123, 0, 0)

    def connect(self, path):
        self.path = path

    def recv(self, size):
        result, self.incoming = self.incoming[:size], self.incoming[size:]
        return result

    def sendall(self, data):
        self.sent += data


class ExposureTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(sys, "path", [str(COMPONENT)] + sys.path))
        self.stack.enter_context(mock.patch.dict(sys.modules))
        original_spec = importlib.util.spec_from_file_location

        def local_spec(name, path, *args, **kwargs):
            if path == "/opt/kin-host-operator/component/server.py":
                path = str(COMPONENT / "server.py")
            return original_spec(name, path, *args, **kwargs)

        self.stack.enter_context(mock.patch.object(importlib.util, "spec_from_file_location", side_effect=local_spec))
        self.bridge = self.load_module("bridge_server", patch_bridge((SOURCE / "bridge_server.py.txt").read_bytes()))
        self.client = self.load_module("bridge_client", (SOURCE / "bridge_client.py.txt").read_bytes())
        self.identity = self.load_module("identity_scope", (SOURCE / "identity_scope.py.txt").read_bytes())
        self.shell = self.load_module("shell_scope", (SOURCE / "shell_scope.py.txt").read_bytes())
        self.core = sys.modules["operator_core"]
        self.server = sys.modules["server"]
        self.operator = FakeOperator()
        self.principal = object()
        self.scope = self.shell.ShellScope(self.operator, self.principal)

    def load_module(self, name, source):
        module = types.ModuleType(name)
        module.__file__ = str(SOURCE / (name + ".py"))
        sys.modules[name] = module
        exec(compile(source, module.__file__, "exec"), module.__dict__)
        return module

    def call(self, name, arguments):
        # Exercise the original client serializer and route name validation,
        # patched bridge parser/error mapping, original ShellScope, and real
        # repaired stdio Adapter. Only command execution is a fake.
        test = self

        class LoopbackConnection(MemoryConnection):
            def sendall(self, data):
                self.sent += data
                server_connection = MemoryConnection(data)
                test.bridge.serve(server_connection, test.scope, {})
                self.incoming = server_connection.sent

        connection = LoopbackConnection()
        with mock.patch.object(self.client.socket, "socket", return_value=connection):
            result = self.client.call(name, arguments)
        self.assertEqual(connection.path, "/run/kin-host-operator/command.sock")
        return result

    def test_schema_exports_force_and_clear_from_real_component(self):
        definitions = {tool["name"]: tool for tool in self.shell.TOOLS}
        self.assertIn("kin_host_clear", self.client.NAMES)
        self.assertIn("kin_host_clear", self.shell.NAMES)
        force = definitions["kin_host_exec"]["inputSchema"]["properties"]["force"]
        self.assertEqual(force["type"], "boolean")
        self.assertIs(force["default"], False)
        self.assertEqual(definitions["kin_host_clear"]["inputSchema"], {
            "type": "object", "properties": {}, "required": [], "additionalProperties": False,
        })
        self.assertFalse(definitions["kin_host_clear"]["annotations"]["readOnlyHint"])

    def test_force_reaches_submit_without_new_privilege_arguments(self):
        for force in (False, True):
            with self.subTest(force=force):
                result = self.call("kin_host_exec", {"request_id": REQUEST_ID, "command": "test command", "force": force})
                self.assertEqual(self.operator.calls[-1], (
                    "submit", self.principal, REQUEST_ID, "test command",
                    {"cwd": ".", "timeout_seconds": 30, "output_limit_bytes": 4096, "force": force},
                ))
                self.assertIs(result["force_requested"], force)
                self.assertEqual(result["build"], "pioneer-host-shell/1")

    def test_default_force_false_is_preserved(self):
        self.call("kin_host_exec", {"request_id": REQUEST_ID, "command": "test command"})
        self.assertIs(self.operator.calls[-1][-1]["force"], False)

    def test_clear_routes_directly_without_command_submission(self):
        result = self.call("kin_host_clear", {})
        self.assertEqual(self.operator.calls, [("clear", self.principal)])
        self.assertEqual(result["archived_count"], 2)
        with self.assertRaisesRegex(ValueError, "^invalid_request$"):
            self.call("kin_host_clear", {"cancel_active": True})
        self.assertEqual(len(self.operator.calls), 1)

    def test_reserved_identity_probe_rejects_force_without_submission(self):
        for force in (False, True):
            with self.subTest(force=force):
                with self.assertRaisesRegex(ValueError, "^invalid_request$"):
                    self.call("kin_host_exec", {"request_id": REQUEST_ID, "command": self.identity.OPERATION, "force": force})
        self.assertEqual(self.operator.calls, [])

    def test_distinct_errors_survive_bridge_and_client(self):
        cases = [
            (self.core.CapacityFullError, "capacity_full"),
            (self.core.BusyError, "operator_busy"),
            (self.core.UnknownStateError, "restart_uncertain"),
            (self.core.LedgerError, "ledger_write_uncertain"),
            (self.core.PreemptionError, "preemption_incomplete"),
            (PermissionError, "unauthorized_route"),
            (ValueError, "invalid_request"),
            (RuntimeError, "operator_unavailable"),
            (KeyError, "operator_error"),
        ]
        for kind, code in cases:
            with self.subTest(code=code):
                self.operator.error = kind("private exception detail must not escape")
                with self.assertRaisesRegex(ValueError, "^" + code + "$"):
                    self.call("kin_host_exec", {"request_id": REQUEST_ID, "command": "test command"})

    def test_peer_rejection_precedes_command_dispatch(self):
        with mock.patch.object(self.bridge, "peer_allowed", return_value=False):
            with self.assertRaisesRegex(ValueError, "^unauthorized_route$"):
                self.call("kin_host_exec", {"request_id": REQUEST_ID, "command": "test command", "force": True})
        self.assertEqual(self.operator.calls, [])

    def test_unrecognized_source_cannot_be_transformed(self):
        with self.assertRaisesRegex(ValueError, "reviewed staged baseline"):
            patch_bridge((SOURCE / "bridge_server.py.txt").read_bytes() + b"\n")

    def test_recovery_spec_matches_source_and_patched_bytes(self):
        spec = json.loads((COMPONENT / "transport-recovery-spec.json").read_text())
        original = (SOURCE / "bridge_server.py.txt").read_bytes()
        replacement = patch_bridge(original)
        self.assertEqual(spec["bridge"]["before_sha256"], hashlib.sha256(original).hexdigest())
        self.assertEqual(spec["bridge"]["after_sha256"], hashlib.sha256(replacement).hexdigest())
        self.assertEqual(spec["bridge"]["replacement_utf8"].encode(), replacement)
        for file in spec["required_source_files"]:
            self.assertEqual(file["sha256"], hashlib.sha256((SOURCE / (Path(file["path"]).name + ".txt")).read_bytes()).hexdigest())
        self.assertEqual(spec["clear_arguments"], {})
        gateway = spec["gateway"]
        self.assertEqual(gateway["gateway_relative_path"], "kin-access/mcp_server.py")
        self.assertEqual(gateway["reload_user_unit"], "kin-access-tunnel.service")
        self.assertIsNone(gateway["installed_sha256"])
        for private_key in ("path", "reload_user", "reload_environment"):
            self.assertNotIn(private_key, gateway)


if __name__ == "__main__":
    unittest.main(verbosity=2)
