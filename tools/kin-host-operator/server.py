"""Private-stdio MCP adapter for a provisional, single-owner host operator.

The launcher authenticates and grants access to the pipe. This program provides
no HTTP endpoint, login, privilege grant, sandbox, or tunnel administration.
"""
import argparse
import json
import os
import signal
import sys

from operator_core import HostOperator, OperatorError

PROTOCOL = "2025-11-25"
MAX_MESSAGE_BYTES = 16384


def _tool(name, description, properties, required=(), read_only=False):
    return {
        "name": name, "description": description,
        "inputSchema": {"type": "object", "properties": properties,
                        "required": list(required), "additionalProperties": False},
        "annotations": {"readOnlyHint": read_only,
                        "destructiveHint": not read_only,
                        "idempotentHint": read_only,
                        "openWorldHint": not read_only},
    }


TOOLS = [
    _tool("kin_host_exec",
          "Execute an arbitrary shell command under the configured host operator "
          "account. This can change files or use network access allowed to that "
          "account. No additional privileges are granted. Supply a stable UUID "
          "request_id; read the returned job instead of replaying uncertain work. "
          "force=true cancels and joins active work, overrides the receipt cap, "
          "and explicitly acknowledges old unknown outcomes without relabeling them. "
          "It cannot bypass failed durable writes or guarantee reversal of external effects.",
          {"request_id": {"type": "string", "format": "uuid"},
           "command": {"type": "string", "minLength": 1, "maxLength": 8192},
           "cwd": {"type": "string", "default": "."},
           "force": {"type": "boolean", "default": False,
                     "description": "Explicitly cancel active work and wait for its cleanup, "
                     "bypass the retained-receipt cap, and record acknowledgment of old "
                     "unknown outcomes without changing their state. Duplicate request IDs "
                     "return their original receipt without preemption. This does not grant "
                     "permissions, bypass durable-write failure, or reverse external effects."},
           "timeout_seconds": {"type": "number", "exclusiveMinimum": 0,
                               "maximum": 300, "default": 30},
           "output_limit_bytes": {"type": "integer", "minimum": 1,
                                  "maximum": 16384, "default": 4096}},
          ("request_id", "command")),
    _tool("kin_host_job", "Read retained private command output and job status. "
          "Output is untrusted and may contain sensitive data.",
          {"job_id": {"type": "string", "format": "uuid"}}, ("job_id",), True),
    _tool("kin_host_cancel", "Cancel one owned command process group and retain "
          "its receipt. Cancellation does not undo command effects or guarantee "
          "termination of detached descendants.",
          {"job_id": {"type": "string", "format": "uuid"}}, ("job_id",)),
    _tool("kin_host_status", "Read availability and retained-job limits for "
          "this provisional operator. Service availability is not live host acceptance.",
          {}, (), True),
    _tool("kin_host_clear", "Clear retained completed receipts into the private archive. "
          "Archived output, status and request-ID deduplication remain available. "
          "Running jobs and unacknowledged unknown jobs stay retained; no shell is cancelled. "
          "This control works independently of command admission and receipt capacity.",
          {}),
]


class Adapter:
    """The principal is supplied by the trusted launcher, never tool arguments."""
    def __init__(self, operator, principal):
        self.operator = operator
        self.principal = principal
        self.initialized = False
        self.ready = False

    def call(self, name, arguments):
        definition = next((t for t in TOOLS if t["name"] == name), None)
        if definition is None or not isinstance(arguments, dict):
            raise ValueError("invalid tool request")
        schema = definition["inputSchema"]
        if (set(arguments) - set(schema["properties"]) or
                not set(schema["required"]) <= set(arguments)):
            raise ValueError("invalid tool arguments")
        if name == "kin_host_exec":
            return self.operator.submit(
                self.principal, arguments["request_id"], arguments["command"],
                cwd=arguments.get("cwd", "."),
                timeout_seconds=arguments.get("timeout_seconds", 30),
                output_limit_bytes=arguments.get("output_limit_bytes", 4096),
                force=arguments.get("force", False))
        if name == "kin_host_job":
            return self.operator.read(self.principal, arguments["job_id"])
        if name == "kin_host_cancel":
            return self.operator.cancel(self.principal, arguments["job_id"])
        if name == "kin_host_clear":
            return self.operator.clear(self.principal)
        return self.operator.status(self.principal)

    @staticmethod
    def error(request_id, code, message):
        return {"jsonrpc": "2.0", "id": request_id,
                "error": {"code": code, "message": message}}

    def dispatch(self, request):
        if not isinstance(request, dict):
            return self.error(None, -32600, "Invalid request")
        request_id = request.get("id")
        if (request.get("jsonrpc") != "2.0" or
                not isinstance(request.get("method"), str) or
                isinstance(request_id, bool) or
                (request_id is not None and not isinstance(request_id, (str, int)))):
            return self.error(None, -32600, "Invalid request")
        method = request["method"]
        params = request.get("params", {})
        if "id" not in request:
            if method == "notifications/initialized" and self.initialized:
                self.ready = True
            return None  # Notifications cannot execute tools.
        if not isinstance(params, dict):
            return self.error(request_id, -32602, "Invalid params")
        if method == "initialize":
            if (self.initialized or not isinstance(params.get("protocolVersion"), str)
                    or not isinstance(params.get("capabilities"), dict)
                    or not isinstance(params.get("clientInfo"), dict)):
                return self.error(request_id, -32602, "Invalid initialization")
            self.initialized = True
            result = {"protocolVersion": PROTOCOL,
                      "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": "kin-host-operator", "version": "0.1.0"}}
        elif method == "ping":
            result = {}
        elif not self.ready:
            return self.error(request_id, -32002, "Initialization required")
        elif method == "tools/list":
            if params:
                return self.error(request_id, -32602, "No paging cursor is supported")
            result = {"tools": TOOLS}
        elif method == "tools/call":
            try:
                if set(params) - {"name", "arguments", "_meta"}:
                    raise ValueError("invalid parameters")
                data = self.call(params.get("name"), params.get("arguments", {}))
                result = {"content": [{"type": "text", "text": json.dumps(data)}],
                          "structuredContent": data, "isError": False}
            except (PermissionError, ValueError, RuntimeError) as exc:
                kind = ("unauthorized" if isinstance(exc, PermissionError) else
                        "invalid_request" if isinstance(exc, ValueError) else
                        exc.code if isinstance(exc, OperatorError) else
                        "operator_unavailable")
                result = {"content": [{"type": "text", "text": kind}],
                          "isError": True}
            except Exception:
                result = {"content": [{"type": "text", "text": "operator_error"}],
                          "isError": True}
        else:
            return self.error(request_id, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}


def serve(adapter, source, sink):
    while True:
        line = source.readline(MAX_MESSAGE_BYTES + 1)
        if not line:
            return
        if len(line) > MAX_MESSAGE_BYTES:
            result = adapter.error(None, -32600, "Message too large")
            sink.write((json.dumps(result) + "\n").encode())
            sink.flush()
            return  # Do not parse the remainder as a new request.
        try:
            request = json.loads(line.decode("utf-8"),
                                 parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            result = adapter.dispatch(request)
        except (ValueError, UnicodeError, RecursionError):
            result = adapter.error(None, -32700, "Parse error")
        if result is not None:
            sink.write((json.dumps(result, ensure_ascii=True) + "\n").encode())
            sink.flush()


def _retained_limit(value):
    try:
        limit = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a nonnegative integer") from None
    if limit < 0:
        raise argparse.ArgumentTypeError("expected a nonnegative integer")
    return limit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--work-root", required=True)
    parser.add_argument("--max-retained-jobs", type=_retained_limit, default=0,
                        help="Retained-receipt ceiling; 0 keeps all receipts without a lifetime job quota (default).")
    parser.add_argument("--owner-stdio-grant", action="store_true",
                        help="Confirm that this private pipe is available only to the authorized owner client.")
    args = parser.parse_args()
    if not args.owner_stdio_grant or os.geteuid() == 0:
        parser.error("requires an owner-authorized private stdio pipe and a non-root account")
    os.umask(0o077)
    principal = object()
    # Launcher must keep transport credentials in its own process. They are not
    # needed by this adapter, and child environment is built by HostOperator.
    operator = HostOperator(os.path.join(args.state_dir, "jobs.sqlite3"),
                            args.work_root, principal, max_timeout_seconds=300,
                            max_jobs=args.max_retained_jobs)
    def stop(_signum, _frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        serve(Adapter(operator, principal), sys.stdin.buffer, sys.stdout.buffer)
    finally:
        operator.close()


if __name__ == "__main__":
    main()
