"""Synthetic consumer reports; no actual actions, display or model training."""
from copy import deepcopy
import json
import unittest

from cockpit import render_frame
from feedback import ConsumerLedger
from trace_store import TraceStore


CONVERSATION = "11111111-1111-4111-8111-111111111111"


def sample_frame():
    catalog = [
        {"id": "check-evidence", "title": "Synthetic evidence review", "facet": "verify_evidence", "contextRef": "repo:demo/evidence.md"},
        {"id": "review-plan", "title": "Synthetic plan review", "facet": "review_plan", "contextRef": "repo:demo/plan.md"},
    ]
    return render_frame({"verify_evidence": 0.8, "review_plan": 0.7}, catalog,
                        [item["id"] for item in catalog], [item["id"] for item in catalog])


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.store = TraceStore()
        self.addCleanup(self.store.close)
        self.ledger = ConsumerLedger(self.store)

    def test_present_binds_digest_and_returns_detached_frame(self):
        rendered = sample_frame()
        offered = self.ledger.present(rendered, CONVERSATION)
        event = self.store.snapshot()[0]
        self.assertEqual(offered["frameId"], event["id"])
        self.assertEqual(offered["frameDigest"], rendered["audit"]["frameDigest"])
        self.assertEqual(event["kind"], "cockpit.rendered")
        self.assertEqual(event["data"]["evidence"], "measured")
        self.assertEqual(event["data"]["controlIds"], ["check-evidence", "review-plan"])
        self.assertNotIn("Synthetic evidence review", json.dumps(event))
        offered["frame"]["controls"].clear()
        rendered["frame"]["controls"].clear()
        self.ledger.feedback(offered["frameId"], ["check-evidence"], [], "useful", "consumer")

    def test_feedback_is_linked_attributed_report_not_proof_of_success(self):
        offered = self.ledger.present(sample_frame(), CONVERSATION)
        response = self.ledger.feedback(offered["frameId"], ["review-plan"], ["retrieve_context"], "missing", "user")
        event = self.store.snapshot()[-1]
        self.assertEqual(event["kind"], "cockpit.feedback")
        self.assertEqual(event["parentId"], offered["frameId"])
        self.assertEqual(event["conversationId"], CONVERSATION)
        self.assertEqual(event["data"]["frameDigest"], offered["frameDigest"])
        self.assertEqual(event["data"]["evidence"], "reported")
        self.assertEqual(event["data"]["source"], "user")
        self.assertEqual(event["data"]["rating"], "missing")
        self.assertFalse(response["feedbackDue"])
        self.assertEqual(self.ledger.pending(), [])

    def test_absent_feedback_remains_pending_and_never_counts_as_success(self):
        offered = self.ledger.present(sample_frame(), CONVERSATION)
        pending = self.ledger.pending()
        self.assertEqual(pending, [{"frameId": offered["frameId"], "frameDigest": offered["frameDigest"], "feedbackDue": True}])
        self.assertEqual(len(self.store.snapshot()), 1)
        self.assertNotIn("rating", self.store.snapshot()[0]["data"])
        pending[0]["frameDigest"] = "changed"
        self.assertEqual(self.ledger.pending()[0]["frameDigest"], offered["frameDigest"])

    def test_used_controls_and_missing_facets_are_allowlisted(self):
        offered = self.ledger.present(sample_frame(), CONVERSATION)
        for used, missing in ((["unshown"], []), (["review-plan", "review-plan"], []), ([], ["freeform private text"]), ([], ["verify_evidence", "verify_evidence"])):
            with self.subTest(used=used, missing=missing), self.assertRaises(ValueError):
                self.ledger.feedback(offered["frameId"], used, missing, "unknown", "consumer")
        self.assertEqual(len(self.store.snapshot()), 1)
        self.assertEqual(len(self.ledger.pending()), 1)

    def test_bad_source_rating_or_frame_cannot_mutate_pending(self):
        offered = self.ledger.present(sample_frame(), CONVERSATION)
        for frame_id, rating, source in (("missing", "unknown", "consumer"), (offered["frameId"], "wonderful!", "consumer"), (offered["frameId"], "useful", "invented-source")):
            with self.subTest(rating=rating, source=source), self.assertRaises(ValueError):
                self.ledger.feedback(frame_id, [], [], rating, source)
        self.assertEqual(len(self.store.snapshot()), 1)
        self.assertEqual(len(self.ledger.pending()), 1)

    def test_capacity_and_duplicate_completion_are_explicit(self):
        ledger = ConsumerLedger(self.store, capacity=1)
        offered = ledger.present(sample_frame(), CONVERSATION)
        with self.assertRaisesRegex(ValueError, "capacity"):
            ledger.present(sample_frame(), CONVERSATION)
        self.assertEqual(len(self.store.snapshot()), 1)
        ledger.feedback(offered["frameId"], [], [], "unknown", "evaluator")
        with self.assertRaisesRegex(ValueError, "already completed"):
            ledger.feedback(offered["frameId"], [], [], "unknown", "evaluator")
        self.assertEqual(len(self.store.snapshot()), 2)
        self.assertTrue(ledger.present(sample_frame(), CONVERSATION)["feedbackDue"])

    def test_tampered_digest_or_size_is_rejected_before_write(self):
        for field, value in (("frameDigest", "0" * 64), ("frameBytes", 1)):
            rendered = sample_frame()
            rendered["audit"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.ledger.present(rendered, CONVERSATION)
        rendered = deepcopy(sample_frame())
        rendered["frame"]["controls"][0]["title"] = "Changed title"
        with self.assertRaises(ValueError):
            self.ledger.present(rendered, CONVERSATION)
        self.assertEqual(self.ledger.pending(), [])
        self.assertEqual(self.store.snapshot(), [])


if __name__ == "__main__":
    unittest.main()
