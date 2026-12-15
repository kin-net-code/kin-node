import unittest
from review import render


class ReviewTests(unittest.TestCase):
    def test_untrusted_display_is_escaped_and_approval_is_not_execution(self):
        rows = [{"request_id": "11111111-1111-4111-8111-111111111111", "digest": "a" * 64,
                 "state": "pending", "envelope": {"control": "<script>bad()</script>", "profile": "example"}}]
        page = render(rows)
        self.assertNotIn("<script>bad()", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("No operations executed.", page)
        self.assertNotIn("fetch(", page)

    def test_malformed_identifier_cannot_inject_an_attribute(self):
        with self.assertRaises(ValueError):
            render([{"request_id": 'x" onclick="bad()', "digest": "a" * 64, "state": "pending"}])

    def test_unknown_effects_cannot_be_selected_for_approval(self):
        page = render([{"request_id": "11111111-1111-4111-8111-111111111111", "digest": "a" * 64,
                        "state": "unknown", "envelope": {"control": "tunnel.create", "profile": "example"}}])
        self.assertIn(" disabled", page)


if __name__ == "__main__":
    unittest.main()
