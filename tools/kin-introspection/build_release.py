#!/usr/bin/env python3
"""Build a deterministic source-only preview ZIP and a sanitized inventory.

No network, package installation, executable bundling, or overwrite is performed.
A source commit is an explicit caller assertion, checked by the clean CI checkout.
Without that assertion the candidate is marked uncommitted, never a release.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import platform
import re
import stat
import sys
import zipfile


ROOT = Path(__file__).resolve().parent
DOCUMENTS = (
    "README.md", "ARCHITECTURE.md", "SECURITY-REVIEW.md", "VALIDATION.md",
    "kin-tool.json", "requirements-lock.txt", "LOCAL-MEASUREMENTS.json",
    "COCKPIT-MODES.md", "BENCHMARK-RESULTS.json",
)
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_SOURCE_BYTES = 16 * 1024 * 1024


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify_interpreter(root):
    lock = (root / "requirements-lock.txt").read_text(encoding="utf-8")
    pins = re.findall(r"^# runtime: CPython==([0-9]+\.[0-9]+\.[0-9]+)$", lock, re.MULTILINE)
    if len(pins) != 1 or platform.python_implementation() != "CPython" or platform.python_version() != pins[0]:
        raise ValueError("runtime does not match the exact committed interpreter pin")


def source_files(root):
    if (root / "schemas").is_symlink():
        raise ValueError("schema directory must not be a symlink")
    paths = {name: root / name for name in DOCUMENTS}
    paths.update({path.name: path for path in root.glob("*.py")})
    paths.update({"schemas/" + path.name: path for path in (root / "schemas").glob("*.json")})
    for name in ("service.py", "inspect_log.py"):
        if name not in paths:
            raise ValueError("required service source is missing")
    if not any(name.startswith("schemas/") for name in paths):
        raise ValueError("schema files are missing")
    license_path = root / "LICENSE"
    paths["LICENSE"] = license_path if license_path.exists() else root.parents[1] / "LICENSE"
    result = {}
    total = 0
    for name, path in sorted(paths.items()):
        if path.is_symlink() or not path.is_file():
            raise ValueError("source input must be a regular non-symlink file")
        with path.open("rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
        total += len(data)
        if len(data) > MAX_FILE_BYTES or total > MAX_SOURCE_BYTES:
            raise ValueError("source package exceeds byte budget")
        result[name] = data
    return result


def archive_bytes(files, commit):
    entries = dict(files)
    entries["SOURCE-MANIFEST.json"] = json_bytes({
        "schema": "kin-source-package/0.1",
        "sourceCommit": commit,
        "status": "preview-candidate",
        "releaseApproved": False,
        "files": {name: digest(data) for name, data in sorted(files.items())},
    })
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for name, data in sorted(entries.items()):
            info = zipfile.ZipInfo("kin-introspection/" + name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, data)
    return buffer.getvalue()


def dependency_inventory(commit):
    packages = set()
    for distribution in importlib.metadata.distributions():
        name, version = distribution.metadata.get("Name"), distribution.version
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}", name)
                or not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.!+_-]{0,199}", version)):
            raise ValueError("installed distribution has unsupported metadata")
        packages.add((name, version))
    return {
        "schema": "kin-installed-dependencies/0.1",
        "sourceCommit": commit,
        "runtimeRequirements": [],
        "buildRequirements": "CPython standard library only",
        "interpreter": {"implementation": platform.python_implementation(), "version": platform.python_version()},
        "platform": {"system": platform.system(), "architecture": platform.machine()},
        "installedDistributions": [{"name": name, "version": version} for name, version in sorted(packages)],
        "auditStatus": "not-performed",
    }


def write_new(path, data):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def build(output, commit):
    verify_interpreter(ROOT)
    if commit is not None and not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("commit must be a full lowercase Git SHA")
    files = source_files(ROOT)
    manifest = json.loads(files["kin-tool.json"])
    release = manifest["release"]
    names = [release[key] for key in ("artifact", "dependency_inventory", "checksum")]
    if any(not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,159}", name) for name in names) or len(set(names)) != 3:
        raise ValueError("release artifact names must be distinct safe basenames")
    archive = archive_bytes(files, commit)
    inventory = json_bytes(dependency_inventory(commit))
    checksums = (f"{digest(archive)}  {names[0]}\n{digest(inventory)}  {names[1]}\n").encode("ascii")
    if output.is_symlink():
        raise ValueError("output directory must not be a symlink")
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any((output / name).exists() or (output / name).is_symlink() for name in names):
        raise ValueError("output exists; choose a fresh directory")
    for name, data in zip(names, (archive, inventory, checksums)):
        write_new(output / name, data)
    return {"artifact": names[0], "sha256": digest(archive), "sourceFiles": len(files), "sourceCommit": commit, "releaseApproved": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "release")
    parser.add_argument("--commit", help="full reviewed commit SHA; omitted for an uncommitted preview")
    args = parser.parse_args()
    try:
        result = build(args.output_dir, args.commit)
    except (OSError, ValueError, KeyError, UnicodeError) as error:
        # Do not expose operating-system paths or arbitrary metadata in failures.
        print("source packaging failed: " + type(error).__name__, file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
