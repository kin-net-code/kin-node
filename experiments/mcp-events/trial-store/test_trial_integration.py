"""Exercise the real protocol core and durable store with a fake receiver."""
import base64
import hashlib
import hmac
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import events
from trial_store import Trial

OWNER = "synthetic-owner"
JOB = "11111111-2222-4333-8444-555555555555"
OTHER = "11111111-2222-4333-8444-555555555556"
HOST = "callback.example.com"
KEY = b"synthetic-key-only-32-bytes-long!"


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = 1000
        self.access = True
        self.candidate = events.candidate(OWNER, {
            "name": events.NAME, "arguments": {"job_id": JOB}, "delivery": {
                "mode": "webhook", "url": "https://callback.example.com/trial",
                "secret": "whsec_" + base64.b64encode(KEY).decode()}, "cursor": None},
            {HOST}, datetime.fromtimestamp(self.clock + 900, timezone.utc))
        self.received = []
        self.responses = [503, 204]
        self.trial = self.reopen()

    def reopen(self):
        return Trial(Path(self.tmp.name) / "private", OWNER, JOB,
                     lambda p, j: self.access and (p, j) == (OWNER, JOB),
                     lambda: self.clock)

    def verify_signature(self, headers, body):
        material = (headers["webhook-id"] + "." + headers["webhook-timestamp"] + ".").encode() + body
        signature = "v1," + base64.b64encode(hmac.new(KEY, material, hashlib.sha256).digest()).decode()
        self.assertTrue(hmac.compare_digest(signature, headers["webhook-signature"]))
        self.assertEqual(headers["X-MCP-Subscription-Id"], self.candidate.id)

    def verify(self, sub):
        challenge, body, headers = events.verification(sub, self.clock)
        self.verify_signature(headers, body)
        echo = events.encode({"challenge": json.loads(body)["challenge"]})
        return events.challenge_matches(challenge, 200, echo)

    def send(self, url, key, sid, eid, body):
        self.assertEqual(url, self.candidate.url)
        self.assertEqual(key, KEY)
        headers = events.headers(SimpleNamespace(key=key, id=sid), eid, body, self.clock)
        self.verify_signature(headers, body)
        self.received.append((headers, body))
        return events.delivery_outcome(self.responses.pop(0))

    def test_signed_retry_reopen_and_revocation(self):
        self.assertEqual(self.trial.subscribe(OWNER, self.candidate, self.verify), 1900)
        eid, body = events.terminal_event(self.candidate, JOB, "completed", datetime.fromtimestamp(self.clock, timezone.utc))
        self.assertFalse(self.trial.queue(OTHER, eid, body))
        self.assertTrue(self.trial.queue(JOB, eid, body))
        self.assertEqual(self.trial.deliver(self.send), "pending")
        self.trial = self.reopen()
        self.clock += 5
        self.assertEqual(self.trial.deliver(self.send), "acknowledged")
        self.assertEqual(len(self.received), 2)
        a, b = self.received
        self.assertEqual(a[1], b[1])
        self.assertEqual(a[0]["webhook-id"], b[0]["webhook-id"])
        self.assertNotEqual(a[0]["webhook-signature"], b[0]["webhook-signature"])
        self.assertEqual(json.loads(b[1])["data"], {"job_id": JOB, "state": "completed"})
        self.assertTrue(self.trial.unsubscribe(OWNER, self.candidate.id))
        self.assertEqual(self.reopen().deliver(self.send), "idle")

    def test_wrong_challenge_cannot_activate(self):
        def wrong(sub):
            challenge, body, headers = events.verification(sub, self.clock)
            self.verify_signature(headers, body)
            return events.challenge_matches(challenge, 200, b'{"challenge":"wrong"}')
        self.assertIsNone(self.trial.subscribe(OWNER, self.candidate, wrong))
        eid, body = events.terminal_event(self.candidate, JOB, "completed", datetime.fromtimestamp(self.clock, timezone.utc))
        self.assertFalse(self.trial.queue(JOB, eid, body))
        self.assertEqual(self.trial.deliver(self.send), "idle")


if __name__ == "__main__":
    unittest.main()
