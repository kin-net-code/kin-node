#!/usr/bin/env python3
"""Render an advisory; --apply mirrors it to one GitHub issue.

Offline: python scripts/standards_notice.py --standards-ref <policy-commit>
Tests: python -m unittest discover -s scripts/tests -p test_standards_notice.py
Delivery: add --apply --repository owner/repo --revision <inspected-commit>
inside GitHub Actions with the repository Actions token; human PATs are not a
supported delivery path. GITHUB_TOKEN is read only for delivery;
contents:read and issues:write suffice.
Use --record to select an existing committed work record instead of STANDARDS.md.
This reads a declaration, not evidence of qualification. No application or build
code is executed from the inspected project. Remove the workflow to stop delivery;
keep decisions in Git, since the issue is only a disposable delivery mirror.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

MARKER = "<!-- kin-standards-notice:v1 -->"
TITLE = "Standards: current working mode"
MANAGED_AUTHOR = "github-actions[bot]"
POLICY_PATH = "docs/engineering/STANDARDS-TAILORING.md"
MAX_RECORD = 65536
MAX_RESPONSE = 1048576
MAX_PAGES = 10
MODES = {"prototype": "prototype", "prototyping": "prototype", "selective": "selective",
         "full": "full applicable", "full applicable": "full applicable"}


class NoticeError(Exception):
    """A bounded, public-safe diagnostic; never wrap response bodies or tokens."""


def commit_ref(value: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{40}", value):
        raise NoticeError("A full 40-character commit reference is required.")
    return value.lower()


def repository_name(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}", value):
        raise NoticeError("A GitHub owner/repository name is required.")
    if value.split("/")[1] in {".", ".."}:
        raise NoticeError("Invalid repository name.")
    return value


def read_assessment(root: Path, record: str) -> tuple[str, str, str]:
    """Return mode, status and digest without copying user-authored prose."""
    path = PurePosixPath(record)
    if (not path.parts or len(record) > 255 or path.is_absolute()
            or ".." in path.parts or "\\" in record or str(path) != record
            or any(ord(char) < 32 for char in record)):
        raise NoticeError("The record must be a normal relative file path.")
    try:
        candidate = root
        for part in path.parts:
            candidate /= part
            if candidate.is_symlink():
                return "unknown", "unreadable", ""
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(candidate, flags), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_RECORD:
                return "unknown", "unreadable", ""
            data = source.read(MAX_RECORD + 1)
        if len(data) > MAX_RECORD:
            return "unknown", "unreadable", ""
        digest = hashlib.sha256(data).hexdigest()
        text = data.decode("utf-8")
    except FileNotFoundError:
        return "unknown", "missing", ""
    except (OSError, UnicodeError):
        return "unknown", "unreadable", ""
    declarations = re.findall(r"^Mode:[ \t]*([^\r\n]*)\r?$", text, re.MULTILINE | re.IGNORECASE)
    mode = declarations[0].strip().lower() if len(declarations) == 1 else "unknown"
    return MODES.get(mode, "unknown"), "present", digest


def render_notice(assessment: tuple[str, str, str], record: str,
                  standards_ref: str, repository: str = "", revision: str = "") -> tuple[str, str]:
    mode, status, digest = assessment
    # Commit/link changes alone must not turn every push into a new notice.
    identity = json.dumps(["v1", record, mode, status, digest], separators=(",", ":"))
    fingerprint = "<!-- assessment:" + hashlib.sha256(identity.encode()).hexdigest() + " -->"
    messages = {
        "prototype": "Keep experiments small; adopt useful checks when reliance, consequences or preventable problems grow.",
        "selective": "Apply the selected controls in the committed work record; reconsider them at a useful change in scope.",
        "full applicable": "Apply the relevant full requirements; verification and release still need their own evidence.",
        "unknown": "At the next useful pause, choose the appropriate mode in local context. A missing or unrecognized declaration does not block work.",
    }
    policy = f"https://github.com/kin-net-code/kin-network/blob/{commit_ref(standards_ref)}/{POLICY_PATH}"
    links = f"[Standards]({policy})"
    if repository and revision and status == "present":
        links += (f" · [Committed work record](https://github.com/{repository_name(repository)}"
                  f"/blob/{commit_ref(revision)}/{quote(record, safe='/')})")
    body = (f"{MARKER}\n{fingerprint}\n\n**Declared mode: {mode}.** {messages[mode]}\n\n"
            f"{links}\n\nA declaration is not a compliance or safety assessment. Keep applicable protections from the start. "
            "Decisions belong in the committed work record; this issue is a delivery mirror. "
            "Close it to acknowledge. Later updates do not reopen it.\n")
    return body, fingerprint


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise NoticeError("GitHub redirects are not followed.")


class GitHub:
    def __init__(self, repository: str, token: str):
        self.base = f"https://api.github.com/repos/{repository_name(repository)}"
        if not token or any(char.isspace() for char in token):
            raise NoticeError("Delivery requires GITHUB_TOKEN from environment injection.")
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2026-03-10", "User-Agent": "kin-standards-notice"}
        self.opener = build_opener(NoRedirect())

    def request(self, method: str, suffix: str, payload: dict | None = None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = dict(self.headers)
        if data is not None:
            headers["Content-Type"] = "application/json"
        try:
            request = Request(self.base + suffix, data=data, headers=headers, method=method)
            with self.opener.open(request, timeout=15) as response:
                raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise NoticeError("GitHub response exceeded the inspection bound.")
            return json.loads(raw)
        except HTTPError as error:
            raise NoticeError(f"GitHub request failed (HTTP {error.code}); delivery was not confirmed.") from None
        except (URLError, OSError, ValueError, RecursionError):
            raise NoticeError("GitHub response could not be read; delivery was not confirmed.") from None


def issue_number(issue) -> int:
    if not isinstance(issue, dict) or type(issue.get("number")) is not int or issue["number"] < 1:
        raise NoticeError("GitHub returned an invalid issue response.")
    return issue["number"]


def sync_notice(api: GitHub, body: str, fingerprint: str) -> tuple[str, int]:
    """Bounded lookup; no retry, comments, labels, state changes or project writes."""
    existing = None
    for page in range(1, MAX_PAGES + 1):
        issues = api.request("GET", f"/issues?state=all&per_page=100&sort=created&direction=asc&page={page}")
        if not isinstance(issues, list) or len(issues) > 100:
            raise NoticeError("GitHub returned an invalid issue list.")
        for issue in issues:
            issue_number(issue)
            if "pull_request" in issue:
                continue
            prior_body = issue.get("body")
            prior_body = "" if prior_body is None else prior_body
            if (not isinstance(prior_body, str) or not isinstance(issue.get("state"), str)
                    or issue["state"] not in {"open", "closed"}):
                raise NoticeError("GitHub returned an invalid issue record.")
            if prior_body.startswith(MARKER + "\n"):
                author = issue.get("user")
                if (not isinstance(author, dict) or author.get("login") != MANAGED_AUTHOR
                        or issue.get("title") != TITLE):
                    raise NoticeError("Notice marker has a different author or title; no issue was changed.")
                if existing is not None:
                    raise NoticeError("Multiple standards notices found; no issue was changed.")
                existing = issue
        if len(issues) < 100:
            break
    else:
        raise NoticeError("Issue scan bound reached; no issue was created.")
    if existing is not None:
        number = issue_number(existing)
        if fingerprint in existing["body"].splitlines():
            return "unchanged", number
        response = api.request("PATCH", f"/issues/{number}", {"body": body})
        if issue_number(response) != number or response.get("body") != body:
            raise NoticeError("Issue update was not confirmed; inspect delivery before retrying.")
        return "updated", number
    response = api.request("POST", "/issues", {"title": TITLE, "body": body})
    number = issue_number(response)
    if response.get("body") != body:
        raise NoticeError("Issue creation was not confirmed; inspect delivery before retrying.")
    return "created", number


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--record", default="STANDARDS.md")
    parser.add_argument("--standards-ref", required=True)
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--revision", default=os.environ.get("GITHUB_SHA", ""))
    parser.add_argument("--apply", action="store_true", help="explicitly deliver the advisory to GitHub")
    args = parser.parse_args(argv)
    try:
        standards_ref = commit_ref(args.standards_ref)
        if args.repository:
            repository_name(args.repository)
        if args.revision:
            commit_ref(args.revision)
        assessment = read_assessment(args.root, args.record)
        body, fingerprint = render_notice(assessment, args.record, standards_ref, args.repository, args.revision)
        if not args.apply:
            print(body, end="")
            return 0
        if not args.revision:
            raise NoticeError("Delivery requires the inspected commit reference.")
        api = GitHub(args.repository, os.environ.get("GITHUB_TOKEN", ""))
        result, number = sync_notice(api, body, fingerprint)
        print(f"Standards advisory {result} (issue #{number}).")
        return 0
    except NoticeError as error:
        print(f"Standards advisory: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
