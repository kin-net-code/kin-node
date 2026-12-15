"""Offline only: synthetic model, temporary synthetic token, fake HTTP response."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
import uuid

import hf_dispatch as h

SYNTHETIC_TOKEN = "hf_" + "FixtureOnlyNotARealCredential123"
RESERVATION_REF = "urn:uuid:11111111-1111-4111-8111-111111111111"
EGRESS_REF = "sha256:" + "e" * 64


def response(text="fixture answer", reason="stop", **changes):
    value = {"model": "fixture/small", "choices": [{"message": {
        "role": "assistant", "content": text}, "finish_reason": reason}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}}
    value.update(changes)
    return 200, "application/json", "identity", h.canonical(value)


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.chmod(0o700)
        self.token = self.root / "synthetic-token"
        self.token.write_text(SYNTHETIC_TOKEN)
        self.token.chmod(0o600)
        self.transport = Mock(return_value=response())
        self.model = h.Model("small", "fixture/small", "together",
            frozenset({"summarize"}), frozenset({"text"}), 2048, 128,
            "fixture:synthetic-not-service-evidence", 2000)
        self.policy = h.Policy(frozenset({"summarize"}), frozenset({"public"}),
                              frozenset({"together"}), "existing-account")
        self.reserve = Mock(side_effect=lambda p: h.Permit(p.digest, RESERVATION_REF, EGRESS_REF, 1100))

    def dispatcher(self, **changes):
        args = dict(catalog=[self.model], policy=self.policy, state_dir=self.root,
                    credential_file=self.token, token_bound=lambda m, messages: 10,
                    reserve=self.reserve, transport=self.transport, clock=lambda: 1000)
        args.update(changes)
        return h.Dispatcher(**args)

    def task(self, **changes):
        task = h.Task(str(uuid.uuid4()), "summarize", "Synthetic text only.",
                      ("small",), frozenset({"text"}), 100, 64)
        return replace(task, **changes)

    def test_one_exact_bounded_request_and_private_receipt(self):
        task = self.task()
        result = self.dispatcher().dispatch(task, data_class="public")
        self.assertEqual((result.status, result.text), ("completed", "fixture answer"))
        body, token, timeout, limit = self.transport.call_args.args
        self.assertEqual(json.loads(body), {"model": "fixture/small:together",
            "messages": [{"role": "user", "content": task.text}], "max_tokens": 64, "stream": False})
        self.assertEqual(token, SYNTHETIC_TOKEN)
        self.assertEqual((timeout, limit), (30, 131072))
        receipts = "".join(p.read_text() for p in self.root.glob("*.json"))
        self.assertNotIn(task.text, receipts)
        self.assertNotIn(SYNTHETIC_TOKEN, receipts + repr(result))
        self.assertTrue(result.untrusted_output)
        self.assertEqual(result.billing_status, "unverified")

    def test_optional_hf_only_profile_never_uses_router_partner(self):
        policy = replace(self.policy, deployment_profile="hf-hosted-only")
        with self.assertRaisesRegex(h.Rejected, "hf_hosted_route_unavailable"):
            self.dispatcher(policy=policy).dispatch(self.task(), data_class="public")
        self.transport.assert_not_called()
        self.reserve.assert_not_called()

    def test_default_existing_account_profile_allows_explicit_partner_grant(self):
        self.assertEqual(h.Policy(frozenset(), frozenset()).deployment_profile, "existing-account")
        self.assertEqual(self.dispatcher().dispatch(self.task(), data_class="public").status, "completed")

    def test_backend_neutral_core_accepts_installed_alternate_adapter(self):
        class Alternate:
            name, destination = "fixture-backend", "fixture:no-network"
            supported_capabilities = frozenset({"text"})
            def validate_model(self, model):
                return model.model_id == "alternate-text-model"
            def authorize_profile(self, policy):
                if policy.deployment_profile != "existing-account":
                    raise h.Rejected("unsupported_profile")
            def build_body(self, model, messages, output_tokens):
                return h.canonical({"engine": model.model_id, "input": messages[0]["content"], "limit": output_tokens})
            def execute(self, plan, credential, policy, output_tokens):
                return "completed", "text_received", "alternate fixture output"
        model = replace(self.model, backend="fixture-backend", model_id="alternate-text-model")
        result = self.dispatcher(catalog=[model], adapter=Alternate()).dispatch(self.task(), data_class="public")
        self.assertEqual((result.backend, result.text), ("fixture-backend", "alternate fixture output"))
        self.transport.assert_not_called()

    def test_provider_not_in_explicit_policy_is_rejected(self):
        with self.assertRaisesRegex(h.Rejected, "requirements_unmet"):
            self.dispatcher(policy=replace(self.policy, allowed_providers=frozenset())).plan(self.task(), data_class="public")

    def test_exact_model_has_no_fallback(self):
        for changes in ({"min_context_tokens": 4096}, {"max_output_tokens": 129},
                        {"required_capabilities": frozenset({"vision"})}):
            with self.subTest(changes=changes), self.assertRaisesRegex(h.Rejected, "requirements_unmet"):
                self.dispatcher().plan(self.task(**changes), data_class="public")
        self.transport.assert_not_called()

    def test_rich_model_does_not_expand_text_adapter_capabilities(self):
        model = replace(self.model, capabilities=frozenset({"text", "vision", "tools"}))
        for capability in ("vision", "tools"):
            with self.subTest(capability=capability), self.assertRaisesRegex(h.Rejected, "requirements_unmet"):
                self.dispatcher(catalog=[model]).dispatch(
                    self.task(required_capabilities=frozenset({"text", capability})),
                    data_class="public")
        self.reserve.assert_not_called()
        self.transport.assert_not_called()
        self.assertEqual(list(self.root.glob("*.attempt.json")), [])

    def test_selects_only_explicit_alternative_meeting_all_requirements(self):
        large = replace(self.model, key="large", model_id="fixture/large", context_tokens=8192)
        plan = self.dispatcher(catalog=[self.model, large]).plan(
            self.task(acceptable_models=("small", "large"), min_context_tokens=4096), data_class="public")
        self.assertEqual(plan.model_key, "large")

    def test_task_bounds_and_egress_fail_before_reservation(self):
        changes = [{"request_id": "../../escape"}, {"kind": "execute"},
                   {"text": "x" * 16385}, {"text": ""}, {"max_output_tokens": True},
                   {"acceptable_models": ("not-allowed",)}, {"min_context_tokens": 0},
                   {"required_capabilities": ["text"]}]
        for value in changes:
            with self.subTest(value=value), self.assertRaises(h.Rejected):
                self.dispatcher().dispatch(self.task(**value), data_class="public")
        with self.assertRaises(h.Rejected):
            self.dispatcher().dispatch(self.task(), data_class="private")
        self.reserve.assert_not_called()

    def test_stale_catalog_and_invalid_model_routes_fail(self):
        for model in (replace(self.model, provider="auto"),
                      replace(self.model, model_id="https://evil.example/model"),
                      replace(self.model, provider="together:fastest")):
            with self.assertRaises(h.Rejected):
                self.dispatcher(catalog=[model])
        with self.assertRaisesRegex(h.Rejected, "requirements_unmet"):
            self.dispatcher(catalog=[replace(self.model, reviewed_until=999)]).plan(self.task(), data_class="public")

    def test_token_accounting_is_required_and_context_is_not_truncated(self):
        for count in (0, True, 8193, 2048):
            with self.subTest(count=count), self.assertRaises(h.Rejected):
                self.dispatcher(token_bound=lambda *args: count).plan(self.task(), data_class="public")
        with self.assertRaisesRegex(h.Rejected, "token_accounting_unavailable"):
            self.dispatcher(token_bound=Mock(side_effect=RuntimeError("private"))).plan(self.task(), data_class="public")

    def test_budget_or_egress_grant_must_match_exact_request(self):
        for permit in (None, h.Permit("wrong", "budget", "egress", 1100),
                       h.Permit("wrong", "", "", 1100)):
            result = self.dispatcher(reserve=lambda p: permit).dispatch(self.task(), data_class="public")
            self.assertEqual(result.status, "rejected")
        self.transport.assert_not_called()

    def test_expired_permit_is_rejected(self):
        result = self.dispatcher(reserve=lambda p: h.Permit(p.digest, RESERVATION_REF, EGRESS_REF, 999)).dispatch(self.task(), data_class="public")
        self.assertEqual(result.code, "spend_or_egress_not_authorized")
        self.transport.assert_not_called()

    def test_authority_is_bound_and_durable_before_credential_and_transport(self):
        task = self.task()
        dispatcher = self.dispatcher()
        plan = dispatcher.plan(task, data_class="public")
        authority_path = self.root / (task.request_id + ".authority.json")
        observed = []
        real_credential = h._credential
        def credential(path):
            record = json.loads(authority_path.read_bytes())
            self.assertEqual(record, {"schema": "inference-authority-receipt/1",
                "request_id": task.request_id, "request_digest": plan.digest,
                "source": "caller-supplied-permit", "reservation_ref": RESERVATION_REF,
                "egress_ref": EGRESS_REF, "expires_at": 1100})
            self.assertEqual(authority_path.stat().st_mode & 0o777, 0o600)
            observed.append("credential")
            return real_credential(path)
        def transport(*args):
            self.assertTrue(authority_path.is_file())
            self.assertEqual(observed, ["credential"])
            observed.append("transport")
            return response()
        self.transport.side_effect = transport
        with patch.object(h, "_credential", side_effect=credential):
            result = dispatcher.dispatch(task, data_class="public")
        self.assertEqual(result.status, "completed")
        terminal = json.loads((self.root / (task.request_id + ".receipt.json")).read_bytes())
        self.assertEqual(terminal["authority_receipt"], {
            "ref": authority_path.name, "sha256": hashlib.sha256(authority_path.read_bytes()).hexdigest()})
        self.assertEqual(observed, ["credential", "transport"])

    def test_authority_record_failure_prevents_effects_and_replay(self):
        real_write = h._write_once
        for write_before_failure in (False, True):
            with self.subTest(write_before_failure=write_before_failure):
                task = self.task()
                def write(directory, name, value):
                    if name.endswith(".authority.json"):
                        if write_before_failure:
                            real_write(directory, name, value)
                        raise OSError("PRIVATE_WRITE_FAILURE " + SYNTHETIC_TOKEN)
                    return real_write(directory, name, value)
                with patch.object(h, "_write_once", side_effect=write), \
                     patch.object(h, "_credential") as credential:
                    result = self.dispatcher().dispatch(task, data_class="public")
                credential.assert_not_called()
                self.assertEqual((result.status, result.code), ("unknown", "authority_receipt_unavailable"))
                terminal = json.loads((self.root / (task.request_id + ".receipt.json")).read_bytes())
                self.assertIsNone(terminal["authority_receipt"])
                self.assertNotIn(SYNTHETIC_TOKEN, json.dumps(terminal) + repr(result))
                with self.assertRaisesRegex(h.Rejected, "request_already_attempted"):
                    self.dispatcher().dispatch(task, data_class="public")
        self.transport.assert_not_called()

    def test_malformed_authority_metadata_is_never_persisted_or_echoed(self):
        bad_refs = ["", "fixture-budget", SYNTHETIC_TOKEN,
                    "https://example.invalid/?token=" + SYNTHETIC_TOKEN,
                    "PRIVATE_TEXT\n" + SYNTHETIC_TOKEN, "urn:uuid:not-a-uuid",
                    "sha256:" + "A" * 64, "x" * 4096, {"token": SYNTHETIC_TOKEN}]
        for field in ("reservation_ref", "egress_ref"):
            for bad in bad_refs:
                task = self.task()
                def reserve(plan):
                    return replace(h.Permit(plan.digest, RESERVATION_REF, EGRESS_REF, 1100), **{field: bad})
                with patch.object(h, "_credential") as credential:
                    result = self.dispatcher(reserve=reserve).dispatch(task, data_class="public")
                self.assertEqual(result.code, "spend_or_egress_not_authorized")
                self.assertFalse((self.root / (task.request_id + ".authority.json")).exists())
                credential.assert_not_called()
        for expiry in (True, float("nan"), float("inf"), 0, 253402300800):
            result = self.dispatcher(reserve=lambda p: h.Permit(p.digest, RESERVATION_REF, EGRESS_REF, expiry)).dispatch(self.task(), data_class="public")
            self.assertEqual(result.code, "spend_or_egress_not_authorized")
        all_records = "".join(p.read_text() for p in self.root.glob("*.json"))
        self.assertNotIn(SYNTHETIC_TOKEN, all_records)
        self.assertNotIn("PRIVATE_TEXT", all_records)
        self.assertNotIn("example.invalid", all_records)
        self.transport.assert_not_called()

    def test_authority_request_digest_cannot_be_rebound(self):
        task = self.task()
        result = self.dispatcher(reserve=lambda p: h.Permit("0" * 64, RESERVATION_REF, EGRESS_REF, 1100)).dispatch(task, data_class="public")
        self.assertEqual(result.code, "spend_or_egress_not_authorized")
        self.assertFalse((self.root / (task.request_id + ".authority.json")).exists())
        self.transport.assert_not_called()

    def test_existing_authority_file_is_never_replaced(self):
        task = self.task()
        authority_path = self.root / (task.request_id + ".authority.json")
        previous = b'{"retained":"existing evidence"}\n'
        authority_path.write_bytes(previous)
        authority_path.chmod(0o600)
        result = self.dispatcher().dispatch(task, data_class="public")
        self.assertEqual(result.code, "authority_receipt_unavailable")
        self.assertEqual(authority_path.read_bytes(), previous)
        self.transport.assert_not_called()

    def test_expiry_is_rechecked_after_receipt_and_credential_preparation(self):
        real_write, real_credential = h._write_once, h._credential
        for expire_during in ("receipt", "credential"):
            with self.subTest(expire_during=expire_during):
                now = [1000]
                task = self.task()
                def write(directory, name, value):
                    real_write(directory, name, value)
                    if name.endswith(".authority.json") and expire_during == "receipt":
                        now[0] = 1100
                def credential(path):
                    token = real_credential(path)
                    now[0] = 1100
                    return token
                with patch.object(h, "_write_once", side_effect=write), \
                     patch.object(h, "_credential", side_effect=credential) as lookup:
                    result = self.dispatcher(clock=lambda: now[0]).dispatch(task, data_class="public")
                self.assertEqual(result.code, "permit_expired")
                self.assertEqual(lookup.call_count, int(expire_during == "credential"))
        self.transport.assert_not_called()

    def test_missing_secret_wrong_mode_and_symlink_are_rejected(self):
        self.token.chmod(0o644)
        result = self.dispatcher().dispatch(self.task(), data_class="public")
        self.assertEqual(result.code, "credential_unavailable")
        link = self.root / "link"
        link.symlink_to(self.token)
        for path in (link, self.root / "absent"):
            result = self.dispatcher(credential_file=path).dispatch(self.task(), data_class="public")
            self.assertEqual(result.code, "credential_unavailable")
        self.transport.assert_not_called()

    def test_timeout_is_unknown_and_cannot_replay_after_restart(self):
        task = self.task()
        self.transport.side_effect = TimeoutError("private upstream detail " + SYNTHETIC_TOKEN)
        result = self.dispatcher().dispatch(task, data_class="public")
        self.assertEqual((result.status, result.code), ("unknown", "transport_outcome_unknown"))
        with self.assertRaisesRegex(h.Rejected, "request_already_attempted"):
            self.dispatcher().dispatch(task, data_class="public")
        self.assertEqual(self.transport.call_count, 1)
        self.assertNotIn(SYNTHETIC_TOKEN, repr(result))

    def test_completed_and_conflicting_job_ids_also_cannot_replay(self):
        task = self.task()
        self.dispatcher().dispatch(task, data_class="public")
        with self.assertRaisesRegex(h.Rejected, "request_already_attempted"):
            self.dispatcher().dispatch(replace(task, text="changed"), data_class="public")
        self.assertEqual(self.transport.call_count, 1)

    def test_redirects_and_provider_errors_are_sanitized_unknown(self):
        for status in (301, 307, 401, 429, 500):
            self.transport.return_value = status, "text/html", "identity", SYNTHETIC_TOKEN.encode()
            result = self.dispatcher().dispatch(self.task(), data_class="public")
            self.assertEqual(result.status, "unknown")
            self.assertIsNone(result.text)
            self.assertNotIn(SYNTHETIC_TOKEN, repr(result))

    def test_malformed_oversized_compressed_duplicate_or_wrong_model_response(self):
        cases = [(200, "application/json", "identity", b'{"choices":[],"choices":[]}'),
                 (200, "application/json", "identity", b"x" * 131073),
                 (200, "application/json", "gzip", b"bytes"),
                 response(model="fixture/other"), response(SYNTHETIC_TOKEN),
                 response("x" * 16385), response(usage={"prompt_tokens": 999, "completion_tokens": 2, "total_tokens": 1001}),
                 response(usage={"prompt_tokens": 5, "completion_tokens": 65, "total_tokens": 70})]
        for value in cases:
            self.transport.return_value = value
            result = self.dispatcher().dispatch(self.task(), data_class="public")
            self.assertEqual(result.code, "invalid_provider_response")
            self.assertIsNone(result.text)

    def test_tool_calls_are_never_executed_or_returned_as_success(self):
        value = json.loads(response()[3])
        value["choices"][0]["message"]["tool_calls"] = [{"function": {"name": "run_shell"}}]
        self.transport.return_value = 200, "application/json", "identity", h.canonical(value)
        self.assertEqual(self.dispatcher().dispatch(self.task(), data_class="public").code,
                         "invalid_provider_response")

    def test_length_is_partial_not_complete(self):
        self.transport.return_value = response(reason="length")
        self.assertEqual(self.dispatcher().dispatch(self.task(), data_class="public").status, "limited")

    def test_http_uses_only_fixed_https_endpoint_and_refuses_redirect_body(self):
        server = Mock(status=307)
        server.getheader.side_effect = lambda key, default="": default
        connection = Mock()
        connection.getresponse.return_value = server
        with patch.object(h.http.client, "HTTPSConnection", return_value=connection) as constructor:
            value = h._http_exchange(b'{}', SYNTHETIC_TOKEN, 2, 100)
        self.assertEqual(constructor.call_args.args, ("router.huggingface.co",))
        self.assertEqual(connection.request.call_args.args, ("POST", "/v1/chat/completions"))
        server.read.assert_not_called()
        self.assertEqual(value[0], 307)
        connection.close.assert_called_once()

    def test_transport_worker_is_killed_on_overall_deadline(self):
        worker, context = Mock(), Mock()
        worker.pid = 123
        context.Process.return_value = worker
        with patch.object(h.multiprocessing, "get_context", return_value=context):
            with self.assertRaises(TimeoutError):
                h.HFTransport()(b'{}', SYNTHETIC_TOKEN, 0.01, 100)
        worker.kill.assert_called_once()
        self.assertIs(context.Process.call_args.kwargs["target"], h._http_worker)


if __name__ == "__main__":
    unittest.main()
