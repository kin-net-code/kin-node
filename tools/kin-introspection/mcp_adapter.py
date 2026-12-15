"""Thin tool-contract adapter. Embed behind the existing authenticated MCP host.

This module does not register itself, implement HTTP, expose a new endpoint,
subscribe to callbacks, or read phone conversations. Authorization belongs to
the host; keep a separate service/mailbox per permitted principal.
"""
from packets import DATA_CLASSES, SCHEMA, SIGNALS, TRIGGERS


def _object(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def tools_list():
    signal = _object({"value": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
                      "source": {"type": "string", "enum": ["measured", "reported", "unknown"]}}, ["value", "source"])
    signal["oneOf"] = [
        {"properties": {"source": {"const": "unknown"}, "value": {"type": "null"}}},
        {"properties": {"source": {"enum": ["measured", "reported"]}, "value": {"type": "number"}}},
    ]
    packet = _object({
        "schema": {"const": SCHEMA}, "purpose": {"const": "introspection-routing"},
        "conversationId": {"type": "string", "format": "uuid"},
        "observationId": {"type": "string", "format": "uuid"},
        "sequence": {"type": "integer", "minimum": 0, "maximum": 9007199254740991},
        "trigger": {"enum": sorted(TRIGGERS)}, "dataClass": {"enum": sorted(DATA_CLASSES)},
        "signals": _object({name: signal for name in SIGNALS}, []),
    }, ["schema", "purpose", "conversationId", "observationId", "sequence", "trigger", "dataClass", "signals"])
    entries = [
        ("kin_introspection_observe", "Record one bounded derived observation and inspect a model pass. No raw conversation text. Results are advisory, uncalibrated scores. Current prototype accepts synthetic inputs only.", _object({"packet": packet}, ["packet"]), False),
        ("kin_introspection_read", "Read permitted evidence after your acknowledged cursor. Reported outcomes are not independent measurements. Check gaps and mailbox generation.", _object({"mailboxId": {"type": "string", "format": "uuid"}, "after": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": 8}}, ["mailboxId"]), True),
        ("kin_introspection_status", "Inspect local recorder limits and failures. Does not imply RTX deployment or live event delivery.", _object({}, []), True),
        ("kin_introspection_feedback", "Record attributed feedback on a retained trace; does not train a model or execute a capability.", _object({"traceId": {"type": "string", "maxLength": 64}, "rating": {"enum": ["useful", "unhelpful", "missed", "unknown"]}, "source": {"enum": ["user", "evaluator", "system"]}}, ["traceId", "rating", "source"]), False),
    ]
    return [{"name": name, "description": description, "inputSchema": schema,
             "annotations": {"readOnlyHint": readonly, "destructiveHint": False, "openWorldHint": False}}
            for name, description, schema, readonly in entries]


def call_tool(service, name, arguments):
    mapping = {"kin_introspection_observe": "observe", "kin_introspection_read": "read", "kin_introspection_status": "status", "kin_introspection_feedback": "feedback"}
    if name not in mapping:
        raise ValueError("unknown introspection tool")
    return service.handle(mapping[name], arguments)
