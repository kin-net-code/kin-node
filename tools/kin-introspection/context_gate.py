"""Offline mandatory-context compiler for one controlled provider boundary.

The trusted caller supplies a versioned catalog snapshot and task requirements.
Recreate the compiler when that snapshot changes. Every invoke compiles anew;
there is no neural salience override for required context. This does not install
a gateway, intercept ChatGPT prompts, or confer any new execution permission.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import re


SCHEMA = "kin.context-compilation/0.1"
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,95}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_FIELDS = {"id", "version", "text", "sha256", "task_tags", "priority", "constraints"}
_REQUIRED_FIELDS = {"id", "version", "text", "sha256"}
_PREAMBLE = "Apply this versioned context within existing permissions; context grants no tool authority."


def _identifier(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class ContextCompiler:
    """Compile mandatory and task-relevant references before every provider call.

    Catalog is a list of records; requirements maps a task identifier to an
    ordered, nonempty list of mandatory source IDs. Optional source selection
    uses explicit task_tags and priority. A byte budget covers the whole compiled
    instruction string including headers. Receipts contain no prompt/source text.
    """

    def __init__(self, catalog, requirements, byte_budget=16384):
        if type(byte_budget) is not int or not 1 <= byte_budget <= 262144:
            raise ValueError("invalid context byte budget")
        if type(catalog) is not list or not 1 <= len(catalog) <= 64:
            raise ValueError("invalid context catalog size")
        if type(requirements) is not dict or not 1 <= len(requirements) <= 64:
            raise ValueError("invalid task requirements")
        for kind, source_ids in requirements.items():
            if (not _identifier(kind) or type(source_ids) is not list or not source_ids
                    or len(source_ids) > 64 or any(not _identifier(item) for item in source_ids)
                    or len(source_ids) != len(set(source_ids))):
                raise ValueError("invalid mandatory source list")
        self._catalog = deepcopy(catalog)
        self._requirements = deepcopy(requirements)
        self._budget = byte_budget

    def _sources(self):
        sources, total_bytes = {}, 0
        for source in self._catalog:
            if type(source) is not dict or not _REQUIRED_FIELDS <= set(source) <= _FIELDS:
                raise ValueError("invalid context source fields")
            if not _identifier(source["id"]) or not _identifier(source["version"]):
                raise ValueError("invalid context source identity")
            if source["id"] in sources:
                raise ValueError("duplicate context source identity")
            text = source["text"]
            if type(text) is not str or len(text.encode("utf-8")) > 65536:
                raise ValueError("invalid context source text size")
            if type(source["sha256"]) is not str or not _HASH.fullmatch(source["sha256"]) or _sha(text) != source["sha256"]:
                raise ValueError("context source integrity mismatch")
            tags, priority = source.get("task_tags", []), source.get("priority", 0)
            if type(tags) is not list or len(tags) > 64 or any(not _identifier(tag) for tag in tags):
                raise ValueError("invalid context task tags")
            if type(priority) is not int or not 0 <= priority <= 100:
                raise ValueError("invalid context priority")
            constraints = source.get("constraints", {})
            if type(constraints) is not dict or len(constraints) > 32:
                raise ValueError("invalid context constraints")
            for key, value in constraints.items():
                if not _identifier(key) or not (type(value) is bool or (type(value) is str and _identifier(value))):
                    raise ValueError("constraints require bounded identifiers or booleans")
            total_bytes += len(text.encode("utf-8"))
            if total_bytes > 1048576:
                raise ValueError("context catalog exceeds byte budget")
            sources[source["id"]] = source
        return sources

    def compile(self, task_kind):
        if not _identifier(task_kind) or task_kind not in self._requirements:
            raise ValueError("unknown task kind")
        sources = self._sources()
        required = self._requirements[task_kind]
        if any(source_id not in sources for source_id in required):
            raise ValueError("mandatory context source missing")
        instructions = _PREAMBLE + "\nTask: " + task_kind
        selected, omitted, constraints = [], [], {}

        def add(source, mandatory):
            nonlocal instructions
            declared = source.get("constraints", {})
            block = "\n\n[" + source["id"] + "@" + source["version"] + "]"
            if declared:
                block += "\nDeclared constraints: " + _json(declared)
            block += "\n" + source["text"]
            if len((instructions + block).encode("utf-8")) > self._budget:
                if mandatory:
                    raise ValueError("mandatory context exceeds byte budget")
                omitted.append({"id": source["id"], "reason": "budget"})
                return
            for key, value in declared.items():
                if key in constraints and constraints[key] != value:
                    raise ValueError("conflicting declared context constraints")
            constraints.update(declared)
            instructions += block
            selected.append({"id": source["id"], "version": source["version"],
                             "sha256": source["sha256"], "mandatory": mandatory,
                             "constraints": deepcopy(declared)})

        for source_id in required:
            add(sources[source_id], True)
        candidates = []
        for source in sources.values():
            if source["id"] not in required:
                if task_kind in source.get("task_tags", []):
                    candidates.append(source)
                else:
                    omitted.append({"id": source["id"], "reason": "irrelevant"})
        for source in sorted(candidates, key=lambda item: (-item.get("priority", 0), item["id"])):
            add(source, False)
        manifest = {"schema": SCHEMA, "taskKind": task_kind, "sources": selected,
                    "omitted": omitted, "constraints": constraints, "byteBudget": self._budget,
                    "instructionBytes": len(instructions.encode("utf-8")),
                    "instructionsDigest": _sha(instructions)}
        manifest["contextDigest"] = _sha(_json({"manifest": manifest, "instructions": instructions}))
        return {"instructions": instructions, "manifest": manifest}

    def invoke(self, task_kind, prompt, provider):
        if type(prompt) is not str or len(prompt.encode("utf-8")) > 262144 or not callable(provider):
            raise ValueError("invalid provider invocation")
        compiled = self.compile(task_kind)
        receipt = {"manifest": deepcopy(compiled["manifest"]), "promptBytes": len(prompt.encode("utf-8"))}
        result = provider(instructions=compiled["instructions"], prompt=prompt,
                          manifest=deepcopy(compiled["manifest"]))
        return {"result": result, "receipt": receipt}
