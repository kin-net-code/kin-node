"""Render a small advisory cockpit from a registry and explicit capability gates.

This pure function cannot discover, authorize, retrieve or execute functionality.
The caller supplies the permitted registry and current availability. Mandatory
context belongs outside this optional frame and is never removed or replaced.
The byte budget covers canonical JSON of ``frame`` only, not its separate audit.
``byteCost`` is an optional estimate for lazy detail, not an enforced download.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import uuid

SCHEMA = "kin.cockpit.frame/0.1"
_ID = re.compile(r"[a-z][a-z0-9._-]{0,63}\Z")
_REPO = re.compile(r"repo:[A-Za-z0-9][A-Za-z0-9._/-]{0,190}\Z")
_REQUIRED = frozenset({"id", "title", "facet", "contextRef"})


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def _identifier(value):
    if type(value) is not str or not _ID.fullmatch(value):
        raise ValueError("invalid registered identifier")
    return value


def _ids(values):
    if type(values) not in (list, tuple, set, frozenset) or len(values) > 256:
        raise ValueError("capability identifiers must be a bounded collection")
    return {_identifier(value) for value in values}


def _context_ref(value):
    if type(value) is not str or len(value) > 196:
        raise ValueError("invalid lazy context reference")
    if _REPO.fullmatch(value):
        parts = value[5:].split("/")
        if all(part and part not in (".", "..") for part in parts):
            return value
    if value.startswith("opaque:"):
        try:
            if str(uuid.UUID(value[7:])) == value[7:]:
                return value
        except ValueError:
            pass
    raise ValueError("context reference must be a compact repo or opaque reference")


def render_frame(scores, catalog, available, authorized, *, max_controls=4, max_bytes=2048):
    """Rank registered positive scores, then apply hard gates and byte limits.

    Scores are uncalibrated. Unknown facets create no controls. Omission IDs and
    reasons belong to the private audit, not to the user-facing frame. Sorting is
    deterministic: descending score, then registered ID. No semantic generation
    or authority inference occurs here; caller assertions remain caller claims.
    """
    if type(max_controls) is not int or not 0 <= max_controls <= 16:
        raise ValueError("invalid control limit")
    if type(max_bytes) is not int or not 1 <= max_bytes <= 16384:
        raise ValueError("invalid frame byte budget")
    if type(scores) is not dict or len(scores) > 64:
        raise ValueError("scores must be a bounded mapping")
    for facet, score in scores.items():
        _identifier(facet)
        if type(score) not in (int, float) or not 0 <= score <= 1 or not math.isfinite(score):
            raise ValueError("scores must be finite numbers in [0,1]")
    if type(catalog) is not list or len(catalog) > 128:
        raise ValueError("catalog must be a bounded registered list")
    available, authorized = _ids(available), _ids(authorized)
    registry, seen = [], set()
    for entry in catalog:
        if type(entry) is not dict or not _REQUIRED <= set(entry) <= _REQUIRED | {"byteCost"}:
            raise ValueError("unsupported registered control fields")
        identifier, facet = _identifier(entry["id"]), _identifier(entry["facet"])
        title = entry["title"]
        if type(title) is not str or not title or len(title.encode("utf-8")) > 160:
            raise ValueError("invalid registered title")
        if any(ord(char) < 32 or 127 <= ord(char) < 160 for char in title):
            raise ValueError("registered title contains control characters")
        if identifier in seen:
            raise ValueError("duplicate registered control")
        seen.add(identifier)
        control = {"id": identifier, "title": title, "facet": facet,
                   "contextRef": _context_ref(entry["contextRef"]),
                   "score": float(scores.get(facet, 0))}
        if "byteCost" in entry:
            cost = entry["byteCost"]
            if type(cost) is not int or not 0 <= cost <= 16 * 1024 * 1024:
                raise ValueError("invalid estimated detail cost")
            control["byteCost"] = cost
        registry.append(control)
    frame = {"schema": SCHEMA, "mandatoryContext": "external",
             "scoresCalibrated": False, "controls": []}
    if len(_canonical(frame)) > max_bytes:
        raise ValueError("byte budget cannot hold the empty frame")
    omitted = []
    for control in sorted(registry, key=lambda item: (-item["score"], item["id"])):
        identifier = control["id"]
        reason = ("unauthorized" if identifier not in authorized else
                  "unavailable" if identifier not in available else
                  "inactive" if control["score"] <= 0 else
                  "limit" if len(frame["controls"]) >= max_controls else None)
        if reason is None:
            frame["controls"].append(control)
            if len(_canonical(frame)) > max_bytes:
                frame["controls"].pop()
                reason = "budget"
        if reason is not None:
            omitted.append({"id": identifier, "reason": reason})
    encoded = _canonical(frame)
    return {"frame": frame, "audit": {
        "frameDigest": hashlib.sha256(encoded).hexdigest(), "frameBytes": len(encoded),
        "registrySize": len(registry), "unknownFacetCount": len(set(scores) - {c["facet"] for c in registry}),
        "omitted": sorted(omitted, key=lambda item: item["id"]),
        "policy": "registered-available-authorized-positive-score-within-budgets",
    }}
