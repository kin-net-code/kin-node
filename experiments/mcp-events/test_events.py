import base64
import hashlib
import hmac
import json
import unittest
from datetime import datetime, timezone

import events as e

JOB = "11111111-2222-4333-8444-555555555555"
OTHER = "11111111-2222-4333-8444-555555555556"
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
HOST = "callback.example.com"
KEY = b"synthetic-key-only-32-bytes-long!"
SECRET = "whsec_" + base64.b64encode(KEY).decode("ascii")


def params(jid=JOB, url="https://callback.example.com/events", secret=SECRET):
    return {"name": e.NAME, "arguments": {"job_id": jid}, "delivery": {
        "mode": "webhook", "url": url, "secret": secret}, "cursor": None}


def candidate(p=None, principal="synthetic-owner"):
    return e.candidate(principal, params() if p is None else p, {HOST}, NOW)


class ProtocolTests(unittest.TestCase):
    def test_definition(self):
        d = e.definition()
        self.assertEqual(d["name"], e.NAME)
        self.assertEqual(d["delivery"], ["webhook"])
        self.assertFalse(d["payloadSchema"]["additionalProperties"])

    def test_idempotent_subscription(self):
        self.assertEqual(candidate().id, candidate().id)
        self.assertNotEqual(candidate().id, candidate(principal="other").id)
        self.assertNotEqual(candidate().id, candidate(params(jid=OTHER)).id)
        self.assertNotEqual(candidate().id, candidate(params(url="https://callback.example.com/other")).id)

    def test_secret_rotation_preserves_identity(self):
        new = candidate(params(secret="whsec_" + base64.b64encode(b"x" * 32).decode()))
        self.assertEqual(candidate().id, new.id)
        self.assertNotEqual(candidate().key, new.key)

    def test_secret_not_in_repr_or_receipt(self):
        sub = candidate()
        self.assertNotIn(SECRET, repr(sub))
        self.assertNotIn("callback.example.com", repr(sub))
        self.assertNotIn("secret", sub.receipt())
        self.assertEqual(sub.receipt()["cursor"], None)

    def test_reject_bad_urls(self):
        for url in ["http://callback.example.com/events", "https://127.0.0.1/events",
                    "https://callback.example.com.evil.test/events", "https://user@callback.example.com/events",
                    "https://callback.example.com:444/events", "https://callback.example.com/events#x",
                    "https://callback.example.com/\n", "https://callback.example.com/\\evil"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                candidate(params(url=url))

    def test_reject_bad_keys(self):
        for secret in ["no-prefix", "whsec_!", "whsec_YQ==", "whsec_" + "a" * 100]:
            with self.subTest(secret=secret), self.assertRaises(ValueError):
                candidate(params(secret=secret))

    def test_reject_bad_filters(self):
        for jid in ["*", "not-an-id", "{11111111-2222-4333-8444-555555555555}"]:
            with self.subTest(jid=jid), self.assertRaises(ValueError):
                candidate(params(jid=jid))
        p = params(); p["arguments"]["all"] = True
        with self.assertRaises(ValueError):
            candidate(p)

    def test_no_replay_or_other_delivery(self):
        p = params(); p["cursor"] = "old"
        with self.assertRaises(ValueError):
            candidate(p)
        p = params(); p["delivery"]["mode"] = "stream"
        with self.assertRaises(ValueError):
            candidate(p)

    def test_exact_body_and_signature(self):
        sub = candidate()
        event_id, body = e.terminal_event(sub, JOB, "completed", NOW)
        h = e.headers(sub, event_id, body, 123456)
        expected = base64.b64encode(hmac.new(KEY, (event_id + ".123456.").encode() + body,
                                             hashlib.sha256).digest()).decode()
        self.assertEqual(h["webhook-signature"], "v1," + expected)
        self.assertEqual(h["webhook-id"], json.loads(body)["eventId"])
        self.assertEqual(h["X-MCP-Subscription-Id"], sub.id)
        self.assertEqual(json.loads(body)["data"], {"job_id": JOB, "state": "completed"})

    def test_retry_stable_id_and_fresh_signature(self):
        sub = candidate()
        event_id, body = e.terminal_event(sub, JOB, "failed", NOW)
        self.assertEqual((event_id, body), e.terminal_event(sub, JOB, "failed", NOW))
        self.assertNotEqual(e.headers(sub, event_id, body, 100)["webhook-signature"],
                            e.headers(sub, event_id, body, 101)["webhook-signature"])

    def test_only_terminal_matching_receipts(self):
        for jid, state in [(OTHER, "completed"), (JOB, "running"), (JOB, "do something")]:
            with self.subTest(jid=jid, state=state), self.assertRaises(ValueError):
                e.terminal_event(candidate(), jid, state, NOW)

    def test_verification_echo(self):
        challenge, body, headers = e.verification(candidate(), 100)
        self.assertEqual(json.loads(body), {"type": "verification", "challenge": challenge})
        self.assertTrue(headers["webhook-id"].startswith("msg_verification_"))
        reply = e.encode({"challenge": challenge})
        self.assertTrue(e.challenge_matches(challenge, 200, reply))
        self.assertFalse(e.challenge_matches(challenge, 302, reply))
        self.assertFalse(e.challenge_matches(challenge, 200, b'{"challenge":"wrong"}'))
        self.assertFalse(e.challenge_matches(challenge, 200, b'bad json'))
        duplicate = b'{"challenge":"wrong","challenge":' + json.dumps(challenge).encode() + b'}'
        self.assertFalse(e.challenge_matches(challenge, 200, duplicate))

    def test_body_and_time_limits(self):
        with self.assertRaises(ValueError):
            e.encode("x" * (e.MAX_BODY + 1))
        with self.assertRaises(ValueError):
            e.headers(candidate(), "bad\nID", b"x", 100)
        with self.assertRaises(ValueError):
            e.terminal_event(candidate(), JOB, "completed", datetime(2026, 1, 1))

    def test_delivery_policy(self):
        for status in [None, 408, 429, 500, 503]:
            self.assertEqual(e.delivery_outcome(status), "retry")
        for status in [301, 400, 401, 403, 413]:
            self.assertEqual(e.delivery_outcome(status), "stop")
        self.assertEqual(e.delivery_outcome(410), "revoke")
        self.assertEqual(e.delivery_outcome(204), "acknowledged")


if __name__ == "__main__":
    unittest.main()
