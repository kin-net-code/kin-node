from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError, URLError


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("standards_notice", ROOT / "scripts" / "standards_notice.py")
assert SPEC is not None and SPEC.loader is not None
NOTICE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(NOTICE)
REF = "a" * 40
REPO = "example/project"


def issue(body="", state="open", number=7):
    return {"number": number, "body": body, "state": state, "title": NOTICE.TITLE,
            "user": {"login": NOTICE.MANAGED_AUTHOR}}


class DeclarationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.record = self.root / "STANDARDS.md"

    def test_modes_are_declarations_and_prose_is_not_copied(self):
        for mode in NOTICE.MODES:
            with self.subTest(mode=mode):
                self.record.write_text(f"Mode: {mode}\nPrivate-looking example prose.\n", encoding="utf-8")
                assessment = NOTICE.read_assessment(self.root, "STANDARDS.md")
                body, _ = NOTICE.render_notice(assessment, "STANDARDS.md", REF)
                self.assertEqual(assessment[0], NOTICE.MODES[mode])
                self.assertIn("not a compliance or safety assessment", body)
                self.assertNotIn("Private-looking", body)

    def test_missing_unknown_duplicate_and_bad_encoding_remain_unknown(self):
        self.assertEqual(NOTICE.read_assessment(self.root, "STANDARDS.md")[:2], ("unknown", "missing"))
        for data in (b"Mode: almost-full\n", b"Mode: full\nMode: prototyping\n", b"\xff"):
            with self.subTest(data=data):
                self.record.write_bytes(data)
                self.assertEqual(NOTICE.read_assessment(self.root, "STANDARDS.md")[0], "unknown")

    def test_large_files_symlinks_and_traversal_are_not_read(self):
        self.record.write_bytes(b"x" * (NOTICE.MAX_RECORD + 1))
        self.assertEqual(NOTICE.read_assessment(self.root, "STANDARDS.md")[:2], ("unknown", "unreadable"))
        (self.root / "link.md").symlink_to(self.record)
        self.assertEqual(NOTICE.read_assessment(self.root, "link.md")[:2], ("unknown", "unreadable"))
        for path in ("../record.md", "/record.md", "a/../record.md", "a\\record.md"):
            with self.subTest(path=path), self.assertRaises(NOTICE.NoticeError):
                NOTICE.read_assessment(self.root, path)

    def test_new_commit_alone_is_quiet_but_record_change_is_not(self):
        self.record.write_text("Mode: prototyping\n", encoding="utf-8")
        assessment = NOTICE.read_assessment(self.root, "STANDARDS.md")
        first = NOTICE.render_notice(assessment, "STANDARDS.md", REF, REPO, REF)
        later = NOTICE.render_notice(assessment, "STANDARDS.md", "b" * 40, REPO, "b" * 40)
        self.assertEqual(first[1], later[1])
        self.assertNotEqual(first[0], later[0])
        self.record.write_text("Mode: selective\nCheck rule calculations.\n", encoding="utf-8")
        changed = NOTICE.render_notice(NOTICE.read_assessment(self.root, "STANDARDS.md"), "STANDARDS.md", REF)
        self.assertNotEqual(first[1], changed[1])

    def test_offline_default_does_not_construct_network_client(self):
        stdout = io.StringIO()
        with patch.object(NOTICE, "GitHub") as client, patch.dict(os.environ, {}, clear=True), redirect_stdout(stdout):
            result = NOTICE.main(["--root", str(self.root), "--standards-ref", REF])
        self.assertEqual(result, 0)
        client.assert_not_called()
        self.assertIn("does not block work", stdout.getvalue())


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.body, self.fingerprint = NOTICE.render_notice(("prototype", "present", "digest"), "STANDARDS.md", REF)
        self.api = Mock()

    def test_creates_once_then_unchanged_push_is_read_only(self):
        self.api.request.side_effect = [[], issue(self.body)]
        self.assertEqual(NOTICE.sync_notice(self.api, self.body, self.fingerprint), ("created", 7))
        self.assertEqual(self.api.request.call_args.args[:2], ("POST", "/issues"))
        self.api.reset_mock(side_effect=True)
        self.api.request.return_value = [issue(self.body)]
        self.assertEqual(NOTICE.sync_notice(self.api, self.body, self.fingerprint), ("unchanged", 7))
        self.assertEqual(self.api.request.call_count, 1)

    def test_acknowledged_issue_stays_closed_without_comments(self):
        self.api.request.return_value = [issue(self.body, state="closed")]
        self.assertEqual(NOTICE.sync_notice(self.api, self.body, self.fingerprint), ("unchanged", 7))
        self.assertEqual(self.api.request.call_count, 1)
        self.api.reset_mock(side_effect=True)
        self.api.request.side_effect = [[issue(NOTICE.MARKER + "\nold", state="closed")], issue(self.body, state="closed")]
        self.assertEqual(NOTICE.sync_notice(self.api, self.body, self.fingerprint), ("updated", 7))
        self.assertEqual(self.api.request.call_args.args, ("PATCH", "/issues/7", {"body": self.body}))

    def test_pull_requests_are_ignored_and_pagination_finds_existing_notice(self):
        page = [issue(number=n) for n in range(1, 101)]
        page[0].update(body=self.body, pull_request={})
        self.api.request.side_effect = [page, [issue(self.body, number=101)]]
        self.assertEqual(NOTICE.sync_notice(self.api, self.body, self.fingerprint), ("unchanged", 101))
        self.assertTrue(self.api.request.call_args.args[1].endswith("page=2"))

    def test_copied_marker_never_authorizes_human_or_other_bot_issue_edits(self):
        for change in ({"user": {"login": "human"}}, {"user": {"login": "other[bot]"}}, {"title": "Another issue"}):
            with self.subTest(change=change):
                foreign = issue(self.body)
                foreign.update(change)
                self.api.reset_mock(side_effect=True)
                self.api.request.return_value = [foreign]
                with self.assertRaises(NOTICE.NoticeError):
                    NOTICE.sync_notice(self.api, self.body, self.fingerprint)
                self.assertTrue(all(call.args[0] == "GET" for call in self.api.request.call_args_list))

    def test_duplicate_notice_on_a_later_page_prevents_any_mutation(self):
        first_page = [issue(number=n) for n in range(1, 101)]
        first_page[0]["body"] = NOTICE.MARKER + "\nprevious assessment"
        self.api.request.side_effect = [first_page, [issue(self.body, number=101)]]
        with self.assertRaises(NOTICE.NoticeError):
            NOTICE.sync_notice(self.api, self.body, self.fingerprint)
        self.assertEqual(self.api.request.call_count, 2)
        self.assertTrue(all(call.args[0] == "GET" for call in self.api.request.call_args_list))

    def test_exhausted_lookup_does_not_update_an_earlier_match(self):
        page = [issue(number=n) for n in range(1, 101)]
        page[0]["body"] = NOTICE.MARKER + "\nprevious assessment"
        self.api.request.return_value = page
        with patch.object(NOTICE, "MAX_PAGES", 1), self.assertRaises(NOTICE.NoticeError):
            NOTICE.sync_notice(self.api, self.body, self.fingerprint)
        self.assertEqual(self.api.request.call_count, 1)

    def test_incomplete_or_malformed_lookup_never_creates_an_issue(self):
        cases = ({}, [None], [{"number": True}], [issue(body=["invalid"])], [issue(body=[])], [issue(state=[])],
                 [issue(self.body), issue(self.body, number=8)])
        for response in cases:
            with self.subTest(response=response):
                self.api.reset_mock(side_effect=True)
                self.api.request.return_value = response
                with self.assertRaises(NOTICE.NoticeError):
                    NOTICE.sync_notice(self.api, self.body, self.fingerprint)
                self.assertTrue(all(call.args[0] == "GET" for call in self.api.request.call_args_list))
        self.api.reset_mock(side_effect=True)
        self.api.request.return_value = [issue(number=n) for n in range(1, 101)]
        with patch.object(NOTICE, "MAX_PAGES", 2), self.assertRaises(NOTICE.NoticeError):
            NOTICE.sync_notice(self.api, self.body, self.fingerprint)
        self.assertEqual(self.api.request.call_count, 2)

    def test_api_failures_do_not_retry_or_disclose_token(self):
        token = "synthetic-" + "sensitive-value"
        api = NOTICE.GitHub(REPO, token)
        for error in (HTTPError("https://api.github.com/", 403, token, {}, None), URLError(token)):
            with self.subTest(error_type=type(error).__name__):
                api.opener = Mock()
                api.opener.open.side_effect = error
                with self.assertRaises(NOTICE.NoticeError) as raised:
                    api.request("POST", "/issues", {"body": self.body})
                self.assertNotIn(token, str(raised.exception))
                self.assertEqual(api.opener.open.call_count, 1)

    def test_response_bounds_invalid_json_and_redirects_are_refused(self):
        api = NOTICE.GitHub(REPO, "synthetic-token")
        for raw in (b"invalid json", b"x" * (NOTICE.MAX_RESPONSE + 1)):
            api.opener = MagicMock()
            api.opener.open.return_value.__enter__.return_value.read.return_value = raw
            with self.assertRaises(NOTICE.NoticeError):
                api.request("GET", "/issues")
        with self.assertRaises(NOTICE.NoticeError):
            NOTICE.NoRedirect().redirect_request(None, None, 302, "redirect", {}, "https://example.invalid/")

    def test_invalid_target_or_reference_never_contacts_github(self):
        stderr = io.StringIO()
        with patch.object(NOTICE, "GitHub") as client, redirect_stderr(stderr):
            result = NOTICE.main(["--standards-ref", REF, "--repository", "../../elsewhere", "--apply"])
        self.assertEqual(result, 1)
        client.assert_not_called()
        with self.assertRaises(NOTICE.NoticeError):
            NOTICE.commit_ref("main")


if __name__ == "__main__":
    unittest.main()
