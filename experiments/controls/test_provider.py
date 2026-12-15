"""Offline provider acceptance tests. No real tunnel/API calls or credentials."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from provider import (ENDPOINT, ProviderError, RunResult, TunnelCLIProvider,
                      _RunnerFault, _run_bounded)


ID = "tunnel_" + "a" * 32
OTHER = "tunnel_" + "b" * 32
NAMESPACED = "tunnel_ab12_" + "c" * 32
MARKER = "kin-owned:4bc6d38c-409e-452b-980f-a01b4bc684af"
SCOPE = {"organization_ids": ["org-test"], "workspace_ids": ["ws-test"]}
SECRET = "sk-admin-TEST-SECRET-NEVER-OUTPUT"


def record(**updates):
    data = {"id": ID, "name": MARKER, "description": MARKER,
            **SCOPE, "request_id": "req_test123"}
    data.update(updates)
    return data


def result(data, code=0, stderr=b""):
    return RunResult(code, json.dumps(data).encode(), stderr)


class MockRunner:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name).resolve()
        self.binary = self.root / "tunnel-client"
        # The executable fixture is never launched by these provider tests.
        self.binary.write_bytes(b"official-release-fixture-for-mocked-tests\n")
        self.binary.chmod(0o700)
        self.digest = hashlib.sha256(self.binary.read_bytes()).hexdigest()
        self.secret_file = self.root / "admin.key"
        self.secret_file.write_text(SECRET)
        self.secret_file.chmod(0o600)

    def tearDown(self):
        self.directory.cleanup()

    def provider(self, runner, **kwargs):
        return TunnelCLIProvider(self.binary, self.digest, self.secret_file,
                                 SCOPE["organization_ids"], SCOPE["workspace_ids"],
                                 runner=runner, **kwargs)

    def assert_safe_error(self, error, code, unknown):
        self.assertEqual(error.code, code)
        self.assertEqual(error.outcome_unknown, unknown)
        self.assertEqual(str(error), code)
        self.assertNotIn(SECRET, repr(error))
        self.assertIsNone(error.__context__)
        self.assertIsNone(error.__cause__)

    def test_create_get_delete_use_verified_argv_and_safe_output(self):
        runner = MockRunner(result(record(creator=SECRET, extra=SECRET)),
                            result(record()),
                            result({"id": "", "name": "", "description": ""}))
        provider = self.provider(runner)
        with patch.dict(os.environ, {"OPENAI_ADMIN_KEY": SECRET,
                                     "CONTROL_PLANE_BASE_URL": "https://invalid.invalid",
                                     "HTTPS_PROXY": "https://invalid.invalid",
                                     "LD_PRELOAD": SECRET}):
            self.assertEqual(provider.create(SCOPE, MARKER), record())
            self.assertEqual(provider.get(ID), record())
            self.assertEqual(provider.delete(ID), {"id": ID, "deleted": True})
        self.assertEqual(len(runner.calls), 3)
        for argv, settings in runner.calls:
            self.assertEqual(argv[0], str(self.binary))
            self.assertEqual(argv[1:3], ["admin", "--json"])
            self.assertEqual(argv[argv.index("--admin-key") + 1],
                             "file:" + str(self.secret_file))
            self.assertEqual(argv[argv.index("--control-plane.base-url") + 1], ENDPOINT)
            self.assertNotIn(SECRET, repr((argv, settings)))
            self.assertEqual(settings["env"],
                             {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"})
        self.assertIn("--confirm", runner.calls[-1][0])

    def test_scope_dict_marker_form_and_namespace_are_supported(self):
        runner = MockRunner(result(record(id=NAMESPACED)))
        self.assertEqual(self.provider(runner).create({**SCOPE, "marker": MARKER})["id"],
                         NAMESPACED)

    def test_invalid_input_cannot_change_scope_endpoint_or_command(self):
        for scope, marker in [({**SCOPE, "workspace_ids": ["ws-foreign"]}, MARKER),
                              ({**SCOPE, "base_url": "https://invalid.invalid"}, MARKER),
                              (SCOPE, "--help"), (SCOPE, "a; touch /tmp/unwanted")]:
            with self.subTest(scope=scope, marker=marker):
                runner = MockRunner()
                with self.assertRaises(ProviderError):
                    self.provider(runner).create(scope, marker)
                self.assertEqual(runner.calls, [])
        runner = MockRunner()
        with self.assertRaises(ProviderError):
            self.provider(runner).delete(ID + "/../../foreign")
        self.assertEqual(runner.calls, [])

    def test_create_rejects_foreign_or_malformed_results_as_unknown(self):
        cases = [record(organization_ids=["org-foreign"]),
                 record(workspace_ids=[]), record(name=SECRET),
                 record(description=[]), record(id="tunnel_wrong"),
                 record(request_id=SECRET), {"id": ID},
                 {"error": {"message": SECRET}}]
        for data in cases:
            with self.subTest(data=data):
                runner = MockRunner(result(data))
                with self.assertRaises(ProviderError) as caught:
                    self.provider(runner).create(SCOPE, MARKER)
                self.assertTrue(caught.exception.outcome_unknown)
                self.assertNotIn(SECRET, str(caught.exception))
                self.assertEqual(len(runner.calls), 1)

    def test_get_rejects_foreign_id_without_mutation_uncertainty(self):
        with self.assertRaises(ProviderError) as caught:
            self.provider(MockRunner(result(record(id=OTHER)))).get(ID)
        self.assert_safe_error(caught.exception, "response_foreign", False)

    def test_unexpected_tenant_associations_rejected(self):
        for operation in ("create", "get", "delete"):
            for tenants, code in [(["tenant-foreign"], "response_foreign"),
                                  (None, "response_invalid"),
                                  ("tenant-foreign", "response_invalid")]:
                with self.subTest(operation=operation, tenants=tenants):
                    runner = MockRunner(result(record(tenant_ids=tenants)))
                    provider = self.provider(runner)
                    with self.assertRaises(ProviderError) as caught:
                        if operation == "create":
                            provider.create(SCOPE, MARKER)
                        else:
                            getattr(provider, operation)(ID)
                    self.assert_safe_error(caught.exception, code, operation != "get")
                    self.assertEqual(len(runner.calls), 1)
        runner = MockRunner(result(record(tenant_ids=[])))
        self.assertEqual(self.provider(runner).get(ID), record())

    def test_duplicate_json_and_oversized_mock_output_are_rejected(self):
        for response, code in [
            (RunResult(0, b'{"id":"a","id":"b"}'), "response_invalid"),
            (RunResult(0, b"x" * 1025), "runner_output_limit"),
            (RunResult(0, b"null"), "response_invalid"),
            (RunResult(0, b"{}", b"x" * 1024), "runner_output_limit"),
        ]:
            with self.subTest(code=code):
                with self.assertRaises(ProviderError) as caught:
                    self.provider(MockRunner(response), output_limit_bytes=1024).create(SCOPE, MARKER)
                self.assert_safe_error(caught.exception, code, True)

    def test_runner_exception_and_timeout_are_sanitized_without_retry(self):
        for failure, code in [(RuntimeError(SECRET), "runner_failed"),
                              (subprocess.TimeoutExpired(SECRET, 1), "runner_timeout")]:
            runner = MockRunner(failure)
            with self.assertRaises(ProviderError) as caught:
                self.provider(runner).create(SCOPE, MARKER)
            self.assert_safe_error(caught.exception, code, True)
            self.assertEqual(len(runner.calls), 1)

    def test_structured_error_contract_and_404_distinction(self):
        cases = [
            (401, SECRET, "upstream_unauthorized", False),
            (403, SECRET, "upstream_forbidden", False),
            (429, SECRET, "upstream_rate_limited", False),
            (404, "Invalid URL (DELETE /v1/tunnels/...) " + SECRET,
             "unsupported_delete", False),
            (404, "not found " + SECRET, "upstream_not_found", False),
            (500, SECRET, "upstream_failed", True),
        ]
        for status, message, code, unknown in cases:
            with self.subTest(status=status, code=code):
                error = {"error": {"message": message, "status_code": status,
                                   "method": "DELETE", "path": "/v1/tunnels/" + ID,
                                   "request_id": "req_test", "mitigation": SECRET}}
                with self.assertRaises(ProviderError) as caught:
                    self.provider(MockRunner(result(error, 1, SECRET.encode()))).delete(ID)
                self.assert_safe_error(caught.exception, code, unknown)

    def test_invalid_error_identity_is_ambiguous(self):
        error = {"error": {"status_code": 403, "method": "DELETE",
                           "path": "/v1/tunnels/" + OTHER, "message": SECRET}}
        with self.assertRaises(ProviderError) as caught:
            self.provider(MockRunner(result(error, 1))).delete(ID)
        self.assert_safe_error(caught.exception, "upstream_failed", True)

    def test_delete_success_must_have_expected_id_or_exact_empty_record(self):
        valid = [record(), {"id": ID, "name": "", "description": ""},
                 {"id": "", "name": "", "description": ""}]
        for data in valid:
            self.assertTrue(self.provider(MockRunner(result(data))).delete(ID)["deleted"])
        for data in [record(id=OTHER), record(deleted=False),
                     {"id": "", "name": "foreign", "description": ""}, {}]:
            with self.assertRaises(ProviderError) as caught:
                self.provider(MockRunner(result(data))).delete(ID)
            self.assertTrue(caught.exception.outcome_unknown)

    def test_hash_rechecked_and_secret_mode_checked_before_execution(self):
        runner = MockRunner()
        provider = self.provider(runner)
        self.binary.write_bytes(b"replaced")
        with self.assertRaises(ProviderError) as caught:
            provider.get(ID)
        self.assert_safe_error(caught.exception, "binary_integrity", False)
        self.assertEqual(runner.calls, [])
        self.binary.write_bytes(b"official-release-fixture-for-mocked-tests\n")
        self.secret_file.chmod(0o644)
        with self.assertRaises(ProviderError) as caught:
            provider.get(ID)
        self.assert_safe_error(caught.exception, "secret_unavailable", False)

    def test_binary_and_secret_symlinks_are_rejected(self):
        original = self.root / "original"
        self.binary.rename(original)
        self.binary.symlink_to(original)
        with self.assertRaises(ProviderError) as caught:
            self.provider(MockRunner())
        self.assertEqual(caught.exception.code, "binary_integrity")
        self.binary.unlink()
        original.rename(self.binary)
        self.secret_file.rename(original)
        self.secret_file.symlink_to(original)
        with self.assertRaises(ProviderError) as caught:
            self.provider(MockRunner())
        self.assertEqual(caught.exception.code, "secret_unavailable")


class BoundedRunnerTests(unittest.TestCase):
    """Exercise local Python fixtures only, never a tunnel executable or network."""

    def test_runner_uses_no_shell_and_separate_stderr(self):
        real_popen = subprocess.Popen
        with patch("provider.subprocess.Popen", wraps=real_popen) as popen:
            response = _run_bounded(
                [sys.executable, "-c", "import sys; print('ok'); print('err', file=sys.stderr)"],
                env={}, timeout=2, output_limit=1024,
            )
        self.assertEqual(response, RunResult(0, b"ok\n", b"err\n"))
        self.assertIs(popen.call_args.kwargs["shell"], False)
        self.assertIs(popen.call_args.kwargs["close_fds"], True)
        self.assertIs(popen.call_args.kwargs["start_new_session"], True)
        self.assertEqual(popen.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_timeout_and_combined_output_limit(self):
        cases = [("import time; time.sleep(2)", .05, "runner_timeout"),
                 ("import sys; sys.stderr.write('x'*4096)", 2, "runner_output_limit")]
        for source, timeout, code in cases:
            with self.subTest(code=code):
                with self.assertRaises(_RunnerFault) as caught:
                    _run_bounded([sys.executable, "-c", source], env={},
                                 timeout=timeout, output_limit=1024)
                self.assertEqual(caught.exception.code, code)


if __name__ == "__main__":
    unittest.main()
