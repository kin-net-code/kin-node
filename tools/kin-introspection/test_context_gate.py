"""Synthetic provider spies only: no model, host or network calls."""
import hashlib
import json
import unittest

from context_gate import ContextCompiler


def source(source_id, text, **extra):
    return {"id": source_id, "version": "v1", "text": text,
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), **extra}


class ContextGateTests(unittest.TestCase):
    def setUp(self):
        self.catalog = [
            source("authority", "Synthetic authority applies.", constraints={"network": "deny"}),
            source("engineering", "Synthetic changes require verification."),
            source("python", "Synthetic Python guide.", task_tags=["subtask", "retry"], priority=10),
            source("painting", "Synthetic unrelated guide.", task_tags=["painting"]),
        ]
        self.requirements = {
            kind: ["authority", "engineering"] for kind in ("prompt", "subtask", "retry", "resume")
        }

    def test_every_prompt_subtask_retry_and_resume_gets_required_context(self):
        compiler = ContextCompiler(self.catalog, self.requirements)
        calls = []
        for task_kind in self.requirements:
            result = compiler.invoke(task_kind, "Synthetic request", lambda **kwargs: calls.append(kwargs) or "ok")
            self.assertEqual(result["result"], "ok")
            included = result["receipt"]["manifest"]["sources"]
            self.assertEqual([item["id"] for item in included if item["mandatory"]], ["authority", "engineering"])
        self.assertEqual(len(calls), 4)
        self.assertTrue(all("Synthetic authority applies." in call["instructions"] for call in calls))

    def test_missing_or_stale_required_source_prevents_provider_call(self):
        called = []
        stale = [dict(item) for item in self.catalog]
        stale[0]["text"] = "Changed without updating its hash."
        for catalog in (self.catalog[1:], stale):
            with self.subTest(catalog_size=len(catalog)), self.assertRaises(ValueError):
                ContextCompiler(catalog, self.requirements).invoke("prompt", "Synthetic", lambda **kw: called.append(kw))
        self.assertEqual(called, [])

    def test_mandatory_budget_overflow_never_drops_a_standard(self):
        called = []
        with self.assertRaisesRegex(ValueError, "mandatory context"):
            ContextCompiler(self.catalog, self.requirements, byte_budget=100).invoke("prompt", "Synthetic", lambda **kw: called.append(kw))
        self.assertEqual(called, [])

    def test_optional_selection_is_relevant_deterministic_and_budgeted(self):
        catalog = self.catalog + [source("large", "x" * 1000, task_tags=["subtask"], priority=99)]
        mandatory_size = ContextCompiler(catalog, self.requirements).compile("prompt")["manifest"]["instructionBytes"]
        compiled = ContextCompiler(catalog, self.requirements, byte_budget=mandatory_size + 100).compile("subtask")
        manifest = compiled["manifest"]
        self.assertEqual([item["id"] for item in manifest["sources"]], ["authority", "engineering", "python"])
        self.assertIn({"id": "large", "reason": "budget"}, manifest["omitted"])
        self.assertIn({"id": "painting", "reason": "irrelevant"}, manifest["omitted"])
        self.assertLessEqual(manifest["instructionBytes"], manifest["byteBudget"])

    def test_constraint_conflict_fails_before_provider(self):
        catalog = self.catalog + [source("conflict", "Synthetic competing rule.", task_tags=["prompt"], constraints={"network": "allow"})]
        called = []
        with self.assertRaisesRegex(ValueError, "conflicting"):
            ContextCompiler(catalog, self.requirements).invoke("prompt", "Synthetic", lambda **kw: called.append(kw))
        self.assertEqual(called, [])

    def test_receipt_is_content_free_and_provider_mutation_cannot_rewrite_it(self):
        compiler = ContextCompiler(self.catalog, self.requirements)

        def provider(**kwargs):
            kwargs["manifest"]["sources"].clear()
            return "Synthetic answer"

        response = compiler.invoke("prompt", "Synthetic private-marker", provider)
        encoded = json.dumps(response["receipt"])
        self.assertNotIn("Synthetic private-marker", encoded)
        self.assertNotIn("Synthetic authority applies.", encoded)
        self.assertEqual(len(response["receipt"]["manifest"]["sources"]), 2)
        self.assertEqual(len(compiler.compile("prompt")["manifest"]["sources"]), 2)

    def test_manifest_binds_exact_compiled_bytes_and_source_version(self):
        first = ContextCompiler(self.catalog, self.requirements).compile("prompt")
        changed = [dict(item) for item in self.catalog]
        changed[0]["version"] = "v2"
        second = ContextCompiler(changed, self.requirements).compile("prompt")
        self.assertEqual(first["manifest"]["instructionsDigest"], hashlib.sha256(first["instructions"].encode("utf-8")).hexdigest())
        self.assertNotEqual(first["manifest"]["contextDigest"], second["manifest"]["contextDigest"])
        self.assertNotEqual(first["instructions"], second["instructions"])

    def test_unknown_task_and_malformed_catalog_are_rejected(self):
        called = []
        with self.assertRaises(ValueError):
            ContextCompiler(self.catalog, self.requirements).invoke("unclassified", "Synthetic", lambda **kw: called.append(kw))
        invalid = self.catalog + [dict(self.catalog[0])]
        with self.assertRaises(ValueError):
            ContextCompiler(invalid, self.requirements).invoke("prompt", "Synthetic", lambda **kw: called.append(kw))
        self.assertEqual(called, [])

    def test_each_invoke_recompiles_instead_of_reusing_a_receipt(self):
        compiler = ContextCompiler(self.catalog, self.requirements)
        original = compiler.compile
        compiled_tasks = []

        def counted(task_kind):
            compiled_tasks.append(task_kind)
            return original(task_kind)

        compiler.compile = counted
        compiler.invoke("retry", "First synthetic attempt", lambda **kw: "ok")
        compiler.invoke("retry", "Second synthetic attempt", lambda **kw: "ok")
        self.assertEqual(compiled_tasks, ["retry", "retry"])


if __name__ == "__main__":
    unittest.main()
