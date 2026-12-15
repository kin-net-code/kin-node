"""Tests of deterministic, bounded, non-executing cockpit frames."""

import copy
import hashlib
import json
import unittest

from cockpit import render_frame


def encoded(frame):
    return json.dumps(frame, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def catalog():
    return [
        {"id": "inspect", "title": "Inspect evidence", "facet": "review",
         "contextRef": "repo:docs/inspection.md", "byteCost": 2048},
        {"id": "recall", "title": "Retrieve relevant context", "facet": "memory",
         "contextRef": "opaque:11111111-1111-4111-8111-111111111111"},
        {"id": "verify", "title": "Verify a claim", "facet": "review",
         "contextRef": "repo:docs/verification.md"},
    ]


ALL = {"inspect", "recall", "verify"}


class CockpitTests(unittest.TestCase):
    def test_only_registered_available_authorized_controls_are_visible(self):
        result = render_frame({"review": 0.9, "memory": 0.8}, catalog(),
                              {"inspect", "recall"}, {"inspect", "verify"})
        self.assertEqual([c["id"] for c in result["frame"]["controls"]], ["inspect"])
        reasons = {c["id"]: c["reason"] for c in result["audit"]["omitted"]}
        self.assertEqual(reasons, {"recall": "unauthorized", "verify": "unavailable"})
        self.assertNotIn("Retrieve relevant context", encoded(result["frame"]).decode())
        self.assertEqual(result["frame"]["mandatoryContext"], "external")
        self.assertFalse(result["frame"]["scoresCalibrated"])

    def test_neural_output_cannot_invent_functionality(self):
        result = render_frame({"imaginary": 1}, catalog(), ALL, ALL)
        self.assertEqual(result["frame"]["controls"], [])
        self.assertEqual(result["audit"]["unknownFacetCount"], 1)
        self.assertTrue(all(item["reason"] == "inactive" for item in result["audit"]["omitted"]))

    def test_ranking_ties_and_frame_digest_are_deterministic(self):
        scores = {"review": 0.8, "memory": 0.8}
        first = render_frame(scores, catalog(), ALL, ALL, max_controls=2)
        second = render_frame(dict(reversed(list(scores.items()))), list(reversed(catalog())),
                              list(reversed(sorted(ALL))), list(ALL), max_controls=2)
        self.assertEqual(first, second)
        self.assertEqual([c["id"] for c in first["frame"]["controls"]], ["inspect", "recall"])
        self.assertEqual(first["audit"]["frameDigest"], hashlib.sha256(encoded(first["frame"])).hexdigest())
        self.assertEqual(first["audit"]["omitted"], [{"id": "verify", "reason": "limit"}])

    def test_exact_canonical_byte_budget_is_enforced(self):
        one = catalog()[:1]
        full = render_frame({"review": 1}, one, ALL, ALL)
        size = len(encoded(full["frame"]))
        exact = render_frame({"review": 1}, one, ALL, ALL, max_bytes=size)
        smaller = render_frame({"review": 1}, one, ALL, ALL, max_bytes=size - 1)
        self.assertEqual(len(exact["frame"]["controls"]), 1)
        self.assertEqual(exact["audit"]["frameBytes"], size)
        self.assertEqual(smaller["frame"]["controls"], [])
        self.assertEqual(smaller["audit"]["omitted"][0]["reason"], "budget")
        self.assertLessEqual(len(encoded(smaller["frame"])), size - 1)
        with self.assertRaises(ValueError):
            render_frame({}, [], [], [], max_bytes=1)

    def test_large_ranked_control_can_be_skipped_for_a_smaller_one(self):
        entries = catalog()
        short = render_frame({"review": 0.7}, [entries[2]], ALL, ALL)
        result = render_frame({"review": 0.7, "memory": 0.9}, entries, ALL, ALL,
                              max_bytes=short["audit"]["frameBytes"])
        self.assertEqual([c["id"] for c in result["frame"]["controls"]], ["verify"])
        self.assertTrue(all(item["reason"] == "budget" for item in result["audit"]["omitted"]))

    def test_unicode_titles_use_actual_encoded_budget(self):
        entries = catalog()[:1]
        entries[0]["title"] = "Résumé — inspection"
        result = render_frame({"review": 1}, entries, ALL, ALL)
        self.assertEqual(result["audit"]["frameBytes"], len(encoded(result["frame"])))
        exact = render_frame({"review": 1}, entries, ALL, ALL, max_bytes=result["audit"]["frameBytes"])
        self.assertEqual(result, exact)

    def test_returned_frame_and_audit_do_not_mutate_inputs_or_later_frames(self):
        entries, scores = catalog(), {"review": 0.9, "memory": 0.7}
        original = copy.deepcopy((entries, scores))
        result = render_frame(scores, entries, ALL, ALL)
        result["frame"]["controls"][0]["title"] = "changed"
        result["audit"]["omitted"].append({"id": "fictional", "reason": "fictional"})
        self.assertEqual((entries, scores), original)
        fresh = render_frame(scores, entries, ALL, ALL)
        self.assertEqual(fresh["frame"]["controls"][0]["title"], "Inspect evidence")
        self.assertEqual(fresh["audit"]["omitted"], [])

    def test_invalid_scores_cannot_crash_or_hide_outside_numeric_bounds(self):
        for value in (True, float("nan"), float("inf"), -0.1, 1.1, 10**400, "0.8", None):
            with self.subTest(value_type=type(value).__name__), self.assertRaises(ValueError):
                render_frame({"review": value}, catalog(), ALL, ALL)
        with self.assertRaises(ValueError):
            render_frame({f"facet{i}": 0.5 for i in range(65)}, catalog(), ALL, ALL)

    def test_registry_is_typed_bounded_and_cannot_supply_commands(self):
        bad_entries = []
        for field, value in (("text", "raw input"), ("command", "run something"),
                             ("contextRef", "https://example.test/remote"),
                             ("contextRef", "repo:../private"),
                             ("contextRef", "repo:docs//private"),
                             ("contextRef", "opaque:not-a-uuid"),
                             ("byteCost", True), ("byteCost", -1),
                             ("title", "control\ncharacters"), ("title", "x" * 161)):
            entry = catalog()[0]
            entry[field] = value
            bad_entries.append(entry)
        for entry in bad_entries:
            with self.subTest(fields=list(entry)), self.assertRaises(ValueError):
                render_frame({"review": 1}, [entry], ALL, ALL)
        with self.assertRaises(ValueError):
            render_frame({}, [catalog()[0]] * 129, ALL, ALL)
        with self.assertRaises(ValueError):
            render_frame({}, [catalog()[0], catalog()[0]], ALL, ALL)
        with self.assertRaises(ValueError):
            render_frame({}, catalog(), [f"cap{i}" for i in range(257)], ALL)

    def test_limits_and_zero_control_frame_are_explicit(self):
        result = render_frame({"review": 1}, catalog(), ALL, ALL, max_controls=0)
        self.assertEqual(result["frame"]["controls"], [])
        for kwargs in ({"max_controls": True}, {"max_controls": 17},
                       {"max_bytes": True}, {"max_bytes": 16385}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                render_frame({}, catalog(), ALL, ALL, **kwargs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
