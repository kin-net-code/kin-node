#!/usr/bin/env python3
"""Fail closed on KinNet registry drift and common information leaks."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import tomllib


ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_PARTS = {
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
    "build", "dist", "release",
}
PROHIBITED_NAMES = {
    "credentials.json", "secrets.json", "id_rsa", "id_ed25519",
}
PROHIBITED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".dmp", ".log"}
EXACT_REQUIREMENT = re.compile(
    r"^[A-Za-z0-9_.-]+(?:\[[A-Za-z0-9_,.-]+\])?==[^\s;]+(?:\s*;.*)?$"
)


def repository_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if any(part in EXCLUDED_PARTS for part in relative.parts):
            continue
        files.append(path)
    return sorted(files)


def scan_paths(files: list[Path]) -> list[str]:
    failures: list[str] = []
    for path in files:
        relative = path.relative_to(ROOT)
        lowered = path.name.casefold()
        if lowered.startswith(".env") and lowered != ".env.example":
            failures.append(f"prohibited environment file: {relative}")
        if lowered in PROHIBITED_NAMES or path.suffix.casefold() in PROHIBITED_SUFFIXES:
            failures.append(f"prohibited sensitive/generated filename: {relative}")
    return failures


def leak_patterns() -> list[tuple[str, re.Pattern[bytes]]]:
    credential_names = b"(?:pass" + b"word|api[_-]?key|access[_-]?token|client[_-]?secret|private[_-]?key)"
    assignment = re.compile(
        rb"(?i)\b" + credential_names + rb"\s*[:=]\s*['\"]?[A-Za-z0-9_./+\-=]{16,}"
    )
    home_prefixes = b"(?:[A-Za-z]:\\\\" + b"Users\\\\|/" + b"Users/|/" + b"home/|/" + b"workspace/)"
    return [
        ("private-key material", re.compile(b"-----BEGIN " + b"(?:RSA |EC |OPENSSH )?" + b"PRIVATE KEY-----")),
        ("AWS access key", re.compile(rb"\bAKIA[0-9A-Z]{16}\b")),
        ("GitHub token", re.compile(rb"\bgh[pousr]_[A-Za-z0-9_]{30,}\b")),
        ("Slack token", re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{20,}\b")),
        ("JWT-like bearer token", re.compile(rb"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
        ("credential-like assignment", assignment),
        ("credential-bearing URL", re.compile(rb"https?://[^/\s:@]+:[^/\s@]+@")),
        ("machine-specific user path", re.compile(home_prefixes)),
        ("email address", re.compile(rb"\b[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")),
    ]


def scan_content(files: list[Path]) -> list[str]:
    failures: list[str] = []
    patterns = leak_patterns()
    for path in files:
        relative = path.relative_to(ROOT)
        data = path.read_bytes()
        for label, pattern in patterns:
            if label == "email address" and b"\x00" in data:
                continue
            if pattern.search(data):
                failures.append(f"possible {label}: {relative}")
    return failures


def safe_repo_path(value: str, label: str, failures: list[str]) -> Path | None:
    candidate = (ROOT / value).resolve()
    try:
        candidate.relative_to(ROOT.resolve())
    except ValueError:
        failures.append(f"{label} escapes repository root: {value}")
        return None
    if not candidate.exists():
        failures.append(f"{label} does not exist: {value}")
        return None
    return candidate


def validate_lock(path: Path, failures: list[str]) -> None:
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not EXACT_REQUIREMENT.fullmatch(line):
            failures.append(
                f"dependency is not exactly pinned: {path.relative_to(ROOT)}:{number}"
            )


def validate_registry() -> list[str]:
    failures: list[str] = []
    index_path = ROOT / "registry" / "tools.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"cannot parse registry/tools.json: {exc}"]
    if index.get("schema") != "kin-tool-index-v1" or not isinstance(index.get("tools"), list):
        return ["registry/tools.json has the wrong schema"]

    entries = index["tools"]
    ids = [entry.get("id") for entry in entries if isinstance(entry, dict)]
    if len(ids) != len(entries) or len(ids) != len(set(ids)):
        failures.append("tool IDs in registry/tools.json must be present and unique")
    if ids != sorted(ids):
        failures.append("tool IDs in registry/tools.json must be sorted")

    tool_dirs = sorted(path for path in (ROOT / "tools").iterdir() if path.is_dir())
    registered_manifests: set[Path] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        manifest_path = safe_repo_path(str(entry.get("manifest", "")), "tool manifest", failures)
        if manifest_path is None:
            continue
        registered_manifests.add(manifest_path)
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            failures.append(f"cannot parse {manifest_path.relative_to(ROOT)}: {exc}")
            continue

        for field in (
            "schema", "id", "name", "version", "status", "summary", "platforms",
            "interfaces", "source", "availability", "release", "security", "capabilities",
        ):
            if field not in manifest:
                failures.append(f"{manifest_path.relative_to(ROOT)} lacks {field}")
        if manifest.get("schema") != "kin-tool-manifest-v1":
            failures.append(f"wrong manifest schema: {manifest_path.relative_to(ROOT)}")
        for field in ("id", "name", "version", "status", "summary", "platforms"):
            if entry.get(field) != manifest.get(field):
                failures.append(f"registry/manifest mismatch for {entry.get('id')}: {field}")
        kinds = [item.get("kind") for item in manifest.get("interfaces", []) if isinstance(item, dict)]
        if entry.get("interfaces") != kinds:
            failures.append(f"registry/manifest mismatch for {entry.get('id')}: interfaces")
        if "desktop" in kinds and "cli" in kinds and "python-api" not in kinds:
            failures.append(f"{entry.get('id')} has desktop and CLI front ends but no shared API")

        source = manifest.get("source", {})
        source_path = safe_repo_path(str(source.get("path", "")), "tool source", failures)
        if source_path is not None and source_path != manifest_path.parent.resolve():
            failures.append(f"manifest is not at its declared source root: {entry.get('id')}")
        for lock_name in source.get("dependency_locks", []):
            lock_path = safe_repo_path(
                str(Path(source.get("path", "")) / lock_name), "dependency lock", failures
            )
            if lock_path is not None:
                validate_lock(lock_path, failures)

        availability = manifest.get("availability", {})
        if availability != {
            "audience": "kin", "requestable": True, "listing": "registry/tools.json"
        }:
            failures.append(f"{entry.get('id')} is not discoverable/requestable by kin")

        release = manifest.get("release", {})
        safe_repo_path(str(release.get("workflow", "")), "release workflow", failures)
        security = manifest.get("security", {})
        safe_repo_path(
            str(Path(source.get("path", "")) / security.get("review", "")),
            "security review", failures,
        )
        if security.get("network_access") == "none" and source_path is not None:
            network_import = re.compile(
                r"^\s*(?:from|import)\s+(?:requests|httpx|aiohttp|socket|urllib|http\.client)\b",
                re.MULTILINE,
            )
            for code_path in source_path.rglob("*.py"):
                if network_import.search(code_path.read_text(encoding="utf-8")):
                    failures.append(f"undeclared network import: {code_path.relative_to(ROOT)}")
        if security.get("telemetry") != "none" or security.get("data_handling") != "local-only":
            failures.append(f"{entry.get('id')} requires an explicit remote-data review")
        if security.get("secrets_required"):
            failures.append(f"{entry.get('id')} declares secrets; repository-wide approval is required")

        if source_path is not None:
            pyproject = source_path / "pyproject.toml"
            if pyproject.is_file():
                project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
                if project.get("version") != manifest.get("version"):
                    failures.append(f"pyproject/manifest version mismatch for {entry.get('id')}")

        for item in manifest.get("interfaces", []):
            if not isinstance(item, dict):
                continue
            doc = str(item.get("documentation", "")).split("#", 1)[0]
            if doc and source_path is not None:
                safe_repo_path(str(Path(source.get("path", "")) / doc), "interface documentation", failures)

    for tool_dir in tool_dirs:
        manifest = (tool_dir / "kin-tool.json").resolve()
        if manifest not in registered_manifests:
            failures.append(f"unregistered software directory: {tool_dir.relative_to(ROOT)}")
    return failures


def main() -> int:
    files = repository_files()
    failures = scan_paths(files) + scan_content(files) + validate_registry()
    if failures:
        print("KinNet repository gate failed:", file=sys.stderr)
        for failure in sorted(set(failures)):
            print(f"- {failure}", file=sys.stderr)
        return 1
    print(f"KinNet repository gate passed: {len(files)} files, registry synchronized, no leak signatures.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

