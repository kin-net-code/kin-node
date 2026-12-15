"""Offline protocol core for a single filtered Kin terminal-job notification.

No networking, subscription persistence, server registration or side effects.
The caller must authenticate the principal, authorize the job, supply an
approved callback-host policy, and verify the callback before storing it.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

NAME = "kin.job.finished"
STATES = ("completed", "failed", "cancelled", "expired")
MAX_BODY = 4096
ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")


def encode(value):
    body = json.dumps(value, ensure_ascii=False, allow_nan=False,
                      sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_BODY:
        raise ValueError("body limit")
    return body


def job_id(value):
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError("canonical UUID required")
    return value


def definition():
    job = {"type": "string", "format": "uuid"}
    return {"name": NAME, "description": "Terminal receipt for one authorized Kin job.",
            "delivery": ["webhook"],
            "inputSchema": {"type": "object", "properties": {"job_id": job},
                            "required": ["job_id"], "additionalProperties": False},
            "payloadSchema": {"type": "object", "properties": {
                "job_id": job, "state": {"type": "string", "enum": list(STATES)}},
                "required": ["job_id", "state"], "additionalProperties": False}}


def callback_url(value, allowed_hosts):
    if (not isinstance(value, str) or len(value) > 2048 or
            any(ord(c) < 33 or ord(c) > 126 for c in value) or "\\" in value):
        raise ValueError("invalid callback URL")
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or
            parts.hostname not in allowed_hosts or parts.username is not None or
            parts.password is not None or parts.port not in (None, 443) or
            parts.fragment or not parts.path.startswith("/")):
        raise ValueError("callback URL outside policy")
    # This is ONLY syntactic policy. DNS, TLS and redirect checks belong to the
    # trusted transport and must be performed on every connection.
    return value


def signing_key(value):
    if not isinstance(value, str) or not value.startswith("whsec_") or len(value) > 100:
        raise ValueError("invalid signing secret")
    try:
        key = base64.b64decode(value[6:], validate=True)
    except ValueError:
        raise ValueError("invalid signing secret") from None
    if not 24 <= len(key) <= 64:
        raise ValueError("invalid signing secret length")
    return key


def utc_time(value):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("timezone-aware timestamp required")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class Candidate:
    """Unverified subscription candidate, never itself a delivery grant."""
    id: str
    principal: str = field(repr=False)
    job_id: str
    url: str = field(repr=False)
    key: bytes = field(repr=False)
    refresh_before: str

    def receipt(self):
        # Only the trusted verification path may return this to a subscriber.
        return {"id": self.id, "refreshBefore": self.refresh_before,
                "cursor": None, "truncated": False}


def candidate(principal, params, allowed_hosts, expires):
    """Validate the protocol shape; caller must supply trusted identity and expiry."""
    if not isinstance(principal, str) or not 1 <= len(principal) <= 128:
        raise ValueError("invalid principal")
    if (type(params) is not dict or set(params) - {"name", "arguments", "delivery", "cursor"}
            or params.get("name") != NAME or params.get("cursor") is not None):
        raise ValueError("invalid event subscription")
    args, delivery = params.get("arguments"), params.get("delivery")
    if type(args) is not dict or set(args) != {"job_id"}:
        raise ValueError("exact job filter required")
    if (type(delivery) is not dict or set(delivery) != {"mode", "url", "secret"}
            or delivery["mode"] != "webhook"):
        raise ValueError("webhook delivery required")
    jid = job_id(args["job_id"])
    url = callback_url(delivery["url"], allowed_hosts)
    key = signing_key(delivery["secret"])
    identity = hashlib.sha256(encode([principal, url, NAME, jid])).hexdigest()
    return Candidate("sub_" + identity, principal, jid, url, key, utc_time(expires))


def headers(sub, event_id, body, signed_at):
    if (not isinstance(event_id, str) or not ID_PATTERN.fullmatch(event_id)
            or type(body) is not bytes or len(body) > MAX_BODY
            or type(signed_at) is not int or not 0 <= signed_at <= 2**63 - 1):
        raise ValueError("invalid signing input")
    signed = f"{event_id}.{signed_at}.".encode("ascii") + body
    mac = base64.b64encode(hmac.digest(sub.key, signed, "sha256")).decode("ascii")
    return {"Content-Type": "application/json", "webhook-id": event_id,
            "webhook-timestamp": str(signed_at), "webhook-signature": "v1," + mac,
            "X-MCP-Subscription-Id": sub.id}


def verification(sub, signed_at):
    challenge = secrets.token_urlsafe(32)
    body = encode({"type": "verification", "challenge": challenge})
    return challenge, body, headers(sub, "msg_verification_" + uuid.uuid4().hex,
                                    body, signed_at)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def challenge_matches(challenge, status, response):
    """Check the echo; the caller owns freshness, single use and activation."""
    if (type(status) is not int or not 200 <= status < 300 or
            type(response) is not bytes or len(response) > MAX_BODY):
        return False
    try:
        payload = json.loads(response, object_pairs_hook=unique_pairs)
        return (type(payload) is dict and set(payload) == {"challenge"}
                and type(payload["challenge"]) is str
                and hmac.compare_digest(payload["challenge"].encode("utf-8"),
                                        challenge.encode("utf-8")))
    except (ValueError, TypeError, RecursionError):
        return False


def terminal_event(sub, jid, state, occurred_at):
    """Encode an already authenticated terminal receipt, or reject a mismatch."""
    if job_id(jid) != sub.job_id or state not in STATES:
        raise ValueError("receipt outside filter")
    event_id = "evt_" + hashlib.sha256(encode([NAME, jid])).hexdigest()
    body = encode({"eventId": event_id, "name": NAME,
                   "timestamp": utc_time(occurred_at), "cursor": None,
                   "data": {"job_id": jid, "state": state}})
    return event_id, body


def delivery_outcome(status):
    """Classification only. A trusted durable outbox sets retry count/deadline."""
    if status is None or (type(status) is int and (status in (408, 429) or 500 <= status < 600)):
        return "retry"
    if type(status) is int and 200 <= status < 300:
        return "acknowledged"
    if type(status) is int and status == 410:
        return "revoke"
    return "stop"
