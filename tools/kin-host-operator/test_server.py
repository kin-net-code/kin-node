import io
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

from server import Adapter, MAX_MESSAGE_BYTES, TOOLS, serve
from operator_core import (BusyError, CapacityFullError, LedgerError,
                           PreemptionError, UnknownStateError)


class FakeOperator:
    def __init__(self):
        self.calls = []

    def submit(self, principal, request_id, command, **kwargs):
        self.calls.append((principal, request_id, command, kwargs))
        return {"job_id": "synthetic", "state": "running"}

    def status(self, principal):
        self.calls.append((principal,))
        return {"busy": False}

    def clear(self, principal):
        self.calls.append((principal, "clear"))
        return {"cleared_jobs": 2, "archived_jobs": 2}


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.principal = object()
        self.operator = FakeOperator()
        self.adapter = Adapter(self.operator, self.principal)

    def request(self, method, params=None):
        return self.adapter.dispatch({"jsonrpc": "2.0", "id": 1,
                                      "method": method, "params": params or {}})

    def ready(self):
        self.request("initialize", {"protocolVersion": "2025-11-25",
                                    "capabilities": {}, "clientInfo": {}})
        self.adapter.dispatch({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def test_requires_initialization(self):
        self.assertIn("error", self.request("tools/list"))
        self.ready()
        self.assertEqual(5, len(self.request("tools/list")["result"]["tools"]))

    def test_arbitrary_command_reaches_shared_api(self):
        self.ready()
        result = self.request("tools/call", {"name": "kin_host_exec", "arguments": {
            "request_id": "synthetic", "command": "printf '%s' arbitrary"}})
        self.assertFalse(result["result"]["isError"])
        self.assertIs(self.operator.calls[0][0], self.principal)
        self.assertEqual("printf '%s' arbitrary", self.operator.calls[0][2])

    def test_force_and_clear_reach_core_without_caller_selected_identity(self):
        self.ready()
        result = self.request("tools/call", {"name": "kin_host_exec", "arguments": {
            "request_id": "synthetic", "command": "true", "force": True}})
        self.assertFalse(result["result"]["isError"])
        self.assertTrue(self.operator.calls[0][3]["force"])
        cleared = self.request("tools/call", {"name": "kin_host_clear"})
        self.assertEqual(cleared["result"]["structuredContent"]["cleared_jobs"], 2)
        self.assertEqual(self.operator.calls[1], (self.principal, "clear"))
        for arguments in ({"cancel_active": True}, {"principal": "other"}, {"force": True}):
            result = self.request("tools/call", {"name": "kin_host_clear", "arguments": arguments})
            self.assertTrue(result["result"]["isError"])
        self.assertEqual(len(self.operator.calls), 2)

    def test_typed_operator_failures_report_static_codes_without_private_details(self):
        self.ready()
        for error in (BusyError, CapacityFullError, LedgerError,
                      PreemptionError, UnknownStateError):
            def fail(*args):
                raise error("private failure detail")
            self.operator.status = fail
            with self.subTest(error=error):
                result = self.request("tools/call", {"name": "kin_host_status"})["result"]
                self.assertTrue(result["isError"])
                self.assertEqual(result["content"][0]["text"], error.code)
                self.assertNotIn("private failure detail", json.dumps(result))

    def test_cannot_supply_actor_or_target(self):
        self.ready()
        for field in ("principal", "actor", "host", "sudo", "env"):
            result = self.request("tools/call", {"name": "kin_host_exec", "arguments": {
                "request_id": "synthetic", "command": "true", field: "caller-chosen"}})
            self.assertTrue(result["result"]["isError"])
        self.assertEqual([], self.operator.calls)

    def test_tool_notifications_have_no_effect(self):
        self.ready()
        self.assertIsNone(self.adapter.dispatch({"jsonrpc": "2.0", "method": "tools/call",
                           "params": {"name": "kin_host_exec", "arguments": {}}}))
        self.assertEqual([], self.operator.calls)

    def test_errors_do_not_echo_private_exception(self):
        self.ready()
        def fail(*args):
            raise RuntimeError("private diagnostic text")
        self.operator.status = fail
        result = self.request("tools/call", {"name": "kin_host_status"})
        self.assertNotIn("private diagnostic", json.dumps(result))
        self.assertTrue(result["result"]["isError"])

    def test_oversized_message_ends_stream(self):
        source = io.BytesIO(b"x" * (MAX_MESSAGE_BYTES + 1) + b"\n{}\n")
        sink = io.BytesIO()
        serve(self.adapter, source, sink)
        self.assertEqual(1, len(sink.getvalue().splitlines()))
        self.assertIn("Message too large", sink.getvalue().decode())

    def test_exception_subclasses_are_sanitized_without_session_crash(self):
        self.ready()
        def fail(*args):
            "\ud800".encode("utf-8")
        self.operator.status = fail
        result = self.request("tools/call", {"name": "kin_host_status"})
        self.assertTrue(result["result"]["isError"])
        self.operator.status = lambda principal: {"busy": False}
        self.assertFalse(self.request("tools/call", {"name": "kin_host_status"})["result"]["isError"])

    def test_invalid_json_and_nonfinite_are_rejected(self):
        for value in (b"{\n", b"NaN\n", b"\xff\n"):
            sink = io.BytesIO()
            serve(self.adapter, io.BytesIO(value), sink)
            self.assertEqual(-32700, json.loads(sink.getvalue())["error"]["code"])

    def test_unknown_and_unexpected_methods(self):
        self.ready()
        self.assertIn("error", self.request("resources/list"))
        self.assertIn("error", self.request("tools/list", {"cursor": "unknown"}))

    def test_schema_marks_execution_as_mutating(self):
        execution = next(t for t in TOOLS if t["name"] == "kin_host_exec")
        self.assertFalse(execution["annotations"]["readOnlyHint"])
        self.assertTrue(execution["annotations"]["openWorldHint"])
        force = execution["inputSchema"]["properties"]["force"]
        self.assertEqual(force["type"], "boolean")
        self.assertFalse(force["default"])
        self.assertIn("wait for its cleanup", force["description"])
        clear = next(t for t in TOOLS if t["name"] == "kin_host_clear")
        self.assertFalse(clear["annotations"]["readOnlyHint"])
        self.assertEqual(clear["inputSchema"]["properties"], {})


class StdioExecutionTests(unittest.TestCase):
    @unittest.skipIf(os.geteuid() == 0, "server intentionally refuses root launch")
    def test_real_marker_readback_and_dedup_through_stdio(self):
        self.exercise_stdio()

    @unittest.skipIf(os.geteuid() == 0, "server intentionally refuses root launch")
    def test_configured_capacity_has_distinct_error_and_keeps_duplicate_receipt(self):
        self.exercise_stdio(("--max-retained-jobs", "1"), expected_limit=1)

    def test_negative_retained_limit_is_a_cli_argument_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).with_name("server.py")),
                 "--state-dir", str(root / "state"), "--work-root", str(root),
                 "--owner-stdio-grant", "--max-retained-jobs", "-1"],
                capture_output=True, timeout=3)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"expected a nonnegative integer", result.stderr)
            self.assertFalse((root / "state").exists())

    def exercise_stdio(self, extra_args=(), expected_limit=0):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            process = subprocess.Popen(
                [sys.executable, "-B", str(Path(__file__).with_name("server.py")),
                 "--state-dir", str(root / "state"), "--work-root", str(root),
                 "--owner-stdio-grant", *extra_args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE)
            buffer = bytearray()

            def send(method, params=None, request_id=1):
                message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
                if request_id is not None:
                    message["id"] = request_id
                process.stdin.write((json.dumps(message) + "\n").encode())
                process.stdin.flush()
                if request_id is None:
                    return
                deadline = time.monotonic() + 3
                while b"\n" not in buffer:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
                        self.fail("MCP response deadline exceeded")
                    chunk = os.read(process.stdout.fileno(), 4096)
                    if not chunk:
                        self.fail("MCP server closed before response")
                    buffer.extend(chunk)
                    self.assertLess(len(buffer), 65536)
                line, remainder = bytes(buffer).split(b"\n", 1)
                buffer[:] = remainder
                return json.loads(line)

            try:
                send("initialize", {"protocolVersion": "2025-11-25",
                                    "capabilities": {}, "clientInfo": {"name": "synthetic-test", "version": "1"}})
                send("notifications/initialized", request_id=None)
                self.assertEqual(5, len(send("tools/list")["result"]["tools"]))
                status = send("tools/call", {"name": "kin_host_status"})["result"]["structuredContent"]
                self.assertEqual(expected_limit, status["max_jobs"])
                self.assertEqual(expected_limit == 0, status["retention_unlimited"])
                malformed = send("tools/call", {"name": "kin_host_exec", "arguments": {
                    "request_id": str(uuid.uuid4()), "command": "\ud800"}})
                self.assertTrue(malformed["result"]["isError"])
                arguments = {"request_id": str(uuid.uuid4()),
                             "command": "printf 'KIN-OPERATOR-LOCAL\\n'; printf x >> marker.txt"}
                submitted = send("tools/call", {"name": "kin_host_exec", "arguments": arguments})
                self.assertFalse(submitted["result"]["isError"])
                job_id = submitted["result"]["structuredContent"]["job_id"]
                deadline = time.monotonic() + 3
                while True:
                    receipt = send("tools/call", {"name": "kin_host_job", "arguments": {"job_id": job_id}})["result"]["structuredContent"]
                    if receipt["state"] != "running":
                        break
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.01)
                self.assertEqual("succeeded", receipt["state"])
                self.assertEqual("KIN-OPERATOR-LOCAL\n", receipt["output"])
                duplicate = send("tools/call", {"name": "kin_host_exec", "arguments": arguments})
                self.assertEqual(job_id, duplicate["result"]["structuredContent"]["job_id"])
                self.assertEqual("x", (root / "marker.txt").read_text())
                if expected_limit == 1:
                    status = send("tools/call", {"name": "kin_host_status"})["result"]["structuredContent"]
                    self.assertTrue(status["capacity_full"])
                    rejected = send("tools/call", {"name": "kin_host_exec", "arguments": {
                        "request_id": str(uuid.uuid4()),
                        "command": "printf unexpected >> marker.txt"}})["result"]
                    self.assertTrue(rejected["isError"])
                    self.assertEqual(rejected["content"][0]["text"], "capacity_full")
                    self.assertEqual("x", (root / "marker.txt").read_text())
                    forced = send("tools/call", {"name": "kin_host_exec", "arguments": {
                        "request_id": str(uuid.uuid4()), "force": True,
                        "command": "printf y >> marker.txt"}})["result"]
                    self.assertFalse(forced["isError"])
                    forced_id = forced["structuredContent"]["job_id"]
                    deadline = time.monotonic() + 3
                    while True:
                        receipt = send("tools/call", {"name": "kin_host_job", "arguments": {
                            "job_id": forced_id}})["result"]["structuredContent"]
                        if receipt["state"] != "running":
                            break
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.01)
                    self.assertEqual(receipt["state"], "succeeded")
                    self.assertTrue(receipt["force_requested"])
                    cleared = send("tools/call", {"name": "kin_host_clear"})["result"]["structuredContent"]
                    self.assertEqual(cleared["cleared_jobs"], 2)
                    self.assertEqual(cleared["retained_jobs"], 0)
                    self.assertEqual(cleared["archived_jobs"], 2)
                    archived = send("tools/call", {"name": "kin_host_exec", "arguments": {
                        **arguments, "force": True}})["result"]["structuredContent"]
                    self.assertEqual(archived["job_id"], job_id)
                    self.assertTrue(archived["archived"])
                    self.assertEqual(archived["output"], "KIN-OPERATOR-LOCAL\n")
                    self.assertEqual("xy", (root / "marker.txt").read_text())
                    invalid_force = send("tools/call", {"name": "kin_host_exec", "arguments": {
                        "request_id": str(uuid.uuid4()), "command": "true", "force": 1}})["result"]
                    self.assertTrue(invalid_force["isError"])
                    self.assertEqual(invalid_force["content"][0]["text"], "invalid_request")
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
                process.stdout.close()
                process.stderr.close()
            self.assertEqual(0, process.returncode)


if __name__ == "__main__":
    unittest.main()
