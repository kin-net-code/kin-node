import copy
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from rails import Denied, Policy, Rails
from provider import ProviderError


class FakeProvider:
    def __init__(self):
        self.records = {}
        self.creates = self.deletes = 0
        self.lose_create = self.lose_delete = False

    def create(self, scope, marker):
        self.creates += 1
        rid = "tunnel_" + str(self.creates)
        record = {"id": rid, "name": marker, "description": marker, **scope}
        self.records[rid] = copy.deepcopy(record)
        if self.lose_create:
            raise TimeoutError("PRIVATE-PROVIDER-DATA")
        return copy.deepcopy(record)

    def get(self, rid):
        return copy.deepcopy(self.records[rid])

    def delete(self, rid):
        self.deletes += 1
        del self.records[rid]
        if self.lose_delete:
            raise TimeoutError("PRIVATE-PROVIDER-DATA")
        return {"id": rid, "deleted": True}


class RailsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name) / "requests.sqlite")
        self.document = json.loads(Path(__file__).with_name("policy.example.json").read_text())
        self.now = 1000.0
        self.rails = Rails(self.path, Policy(self.document), clock=lambda: self.now)
        self.provider = FakeProvider()

    def tearDown(self):
        self.rails.close()
        self.temp.cleanup()

    def propose(self, control="tunnel.create", target=None, request_id=None):
        return self.rails.propose("agent", request_id or str(uuid.uuid4()), control, "example", target=target)

    def approve(self, row):
        return self.rails.review("owner", [{"request_id": row["request_id"], "digest": row["digest"]}], approve=True)

    def create(self):
        row = self.propose()
        self.approve(row)
        return self.rails.execute("operator", row["request_id"], self.provider)

    def test_review_then_effect_then_replay(self):
        row = self.propose()
        with self.assertRaisesRegex(Denied, "not_approved"):
            self.rails.execute("operator", row["request_id"], self.provider)
        self.approve(row)
        result = self.rails.execute("operator", row["request_id"], self.provider)
        self.assertEqual(result["state"], "succeeded")
        self.assertEqual(result, self.rails.execute("operator", row["request_id"], self.provider))
        self.assertEqual(self.provider.creates, 1)
        self.assertEqual(result["result"]["effect"], "record_created")

    def test_same_uuid_conflicting_payload_rejected(self):
        row = self.propose()
        self.assertEqual(row, self.propose(request_id=row["request_id"]))
        with self.assertRaisesRegex(Denied, "request_id_conflict"):
            self.rails.propose("agent", row["request_id"], "tunnel.create", "foreign")

    def test_requester_cannot_approve_or_execute(self):
        row = self.propose()
        with self.assertRaisesRegex(Denied, "actor_denied"):
            self.rails.review("agent", [{"request_id": row["request_id"], "digest": row["digest"]}], approve=True)
        with self.assertRaisesRegex(Denied, "actor_denied"):
            self.rails.execute("agent", row["request_id"], self.provider)

    def test_batch_approval_atomic_and_digest_bound(self):
        first, second = self.propose(), self.propose()
        choices = [{"request_id": first["request_id"], "digest": first["digest"]},
                   {"request_id": second["request_id"], "digest": "0" * 64}]
        with self.assertRaisesRegex(Denied, "review_digest_mismatch"):
            self.rails.review("owner", choices, approve=True)
        self.assertEqual(self.rails.inspect(first["request_id"])["state"], "pending")
        choices[1]["digest"] = second["digest"]
        self.assertTrue(all(r["state"] == "approved" for r in self.rails.review("owner", choices, approve=True)))

    def test_expired_approval_not_executed(self):
        row = self.propose()
        self.approve(row)
        self.now += 901
        with self.assertRaisesRegex(Denied, "expired"):
            self.rails.execute("operator", row["request_id"], self.provider)
        self.assertEqual(self.provider.creates, 0)

    def test_policy_change_invalidates_approval(self):
        row = self.propose()
        self.approve(row)
        self.document["revision"] = "changed"
        self.rails.policy = Policy(self.document)
        with self.assertRaisesRegex(Denied, "policy_changed"):
            self.rails.execute("operator", row["request_id"], self.provider)

    def test_standing_grant_needs_no_individual_review(self):
        self.document["controls"]["tunnel.create"]["mode"] = "standing"
        self.rails.policy = Policy(self.document)
        row = self.propose()
        self.assertEqual(row["approved_by"], "standing-policy")
        self.assertEqual(self.rails.execute("operator", row["request_id"], self.provider)["state"], "succeeded")

    def test_stop_survives_restart(self):
        row = self.propose()
        self.approve(row)
        self.rails.stop("owner")
        self.rails.close()
        self.rails = Rails(self.path, Policy(self.document), clock=lambda: self.now)
        with self.assertRaisesRegex(Denied, "stopped"):
            self.rails.execute("operator", row["request_id"], self.provider)
        self.rails.resume("owner")
        self.assertEqual(self.rails.execute("operator", row["request_id"], self.provider)["state"], "succeeded")

    def test_foreign_resource_cannot_be_deleted(self):
        with self.assertRaisesRegex(Denied, "unknown_resource"):
            self.propose("tunnel.delete", "res_" + str(uuid.uuid4()))
        self.assertEqual(self.provider.deletes, 0)

    def test_protected_resource_even_if_owned(self):
        created = self.create()
        self.document["profiles"]["example"]["protected_ids"].append(created["result"]["provider_id"])
        self.rails.policy = Policy(self.document)
        with self.assertRaisesRegex(Denied, "protected_resource"):
            self.propose("tunnel.delete", created["resource"])

    def test_runtime_or_dependencies_prevent_deletion(self):
        created = self.create()
        self.rails.set_runtime_state("operator", created["resource"], stopped=False, dependencies=0)
        with self.assertRaisesRegex(Denied, "resource_in_use"):
            self.propose("tunnel.delete", created["resource"])
        self.rails.set_runtime_state("operator", created["resource"], stopped=True, dependencies=1)
        with self.assertRaisesRegex(Denied, "resource_in_use"):
            self.propose("tunnel.delete", created["resource"])

    def test_runtime_change_invalidates_pending_delete(self):
        created = self.create()
        row = self.propose("tunnel.delete", created["resource"])
        self.approve(row)
        self.rails.set_runtime_state("operator", created["resource"], stopped=False, dependencies=0)
        with self.assertRaisesRegex(Denied, "resource_changed"):
            self.rails.execute("operator", row["request_id"], self.provider)

    def test_remote_scope_drift_prevents_delete(self):
        created = self.create()
        row = self.propose("tunnel.delete", created["resource"])
        self.approve(row)
        self.provider.records[created["result"]["provider_id"]]["workspace_ids"] = ["foreign"]
        self.assertEqual(self.rails.execute("operator", row["request_id"], self.provider)["state"], "failed")
        self.assertEqual(self.provider.deletes, 0)

    def test_delete_receipt_and_tombstone_survive_restart(self):
        created = self.create()
        row = self.propose("tunnel.delete", created["resource"])
        self.approve(row)
        result = self.rails.execute("operator", row["request_id"], self.provider)
        self.rails.close()
        self.rails = Rails(self.path, Policy(self.document), clock=lambda: self.now)
        self.assertEqual(result, self.rails.execute("operator", row["request_id"], self.provider))
        self.assertEqual(self.provider.deletes, 1)

    def test_lost_create_response_is_unknown_and_never_retried(self):
        row = self.propose()
        self.approve(row)
        self.provider.lose_create = True
        result = self.rails.execute("operator", row["request_id"], self.provider)
        self.assertEqual(result["state"], "unknown")
        self.rails.close()
        self.rails = Rails(self.path, Policy(self.document), clock=lambda: self.now)
        self.assertEqual(result, self.rails.execute("operator", row["request_id"], self.provider))
        self.assertEqual(self.provider.creates, 1)
        self.assertNotIn("PRIVATE-PROVIDER-DATA", json.dumps(self.rails.receipts()))

    def test_lost_delete_response_is_unknown(self):
        created = self.create()
        row = self.propose("tunnel.delete", created["resource"])
        self.approve(row)
        self.provider.lose_delete = True
        self.assertEqual(self.rails.execute("operator", row["request_id"], self.provider)["state"], "unknown")
        self.assertEqual(self.provider.deletes, 1)

    def test_interrupted_operation_requires_reconciliation(self):
        row = self.propose()
        self.approve(row)
        self.rails.db.execute("UPDATE requests SET state='running' WHERE id=?", (row["request_id"],))
        self.assertEqual(self.rails.recover_interrupted("operator"), 1)
        self.assertEqual(self.rails.execute("operator", row["request_id"], self.provider)["state"], "unknown")
        self.assertEqual(self.provider.creates, 0)

    def test_unknown_effect_blocks_other_mutations(self):
        first, second = self.propose(), self.propose()
        self.approve(first)
        self.approve(second)
        self.provider.lose_create = True
        self.rails.execute("operator", first["request_id"], self.provider)
        with self.assertRaisesRegex(Denied, "operation_unresolved"):
            self.rails.execute("operator", second["request_id"], self.provider)
        self.assertEqual(self.provider.creates, 1)

    def test_queue_capacity_is_not_lifetime_creation_limit(self):
        self.document["max_pending"] = 1
        self.rails.policy = Policy(self.document)
        for _ in range(3):
            self.create()
        row = self.propose()
        with self.assertRaisesRegex(Denied, "queue_full"):
            self.propose()
        self.assertEqual(self.provider.creates, 3)

    def test_unrecognized_control_and_policy_keys_fail_closed(self):
        with self.assertRaises(Denied):
            self.propose("shell.exec")
        self.document["arbitrary_url"] = "https://example.invalid"
        with self.assertRaisesRegex(Denied, "policy_schema"):
            Policy(self.document)

    def test_two_database_connections_do_not_repeat_effect(self):
        row = self.propose()
        self.approve(row)
        other = Rails(self.path, Policy(self.document), clock=lambda: self.now)
        provider = self.provider
        outer = self
        original = provider.create
        def nested(scope, marker):
            with outer.assertRaisesRegex(Denied, "not_approved"):
                other.execute("operator", row["request_id"], provider)
            return original(scope, marker)
        provider.create = nested
        try:
            self.assertEqual(self.rails.execute("operator", row["request_id"], provider)["state"], "succeeded")
            self.assertEqual(provider.creates, 1)
        finally:
            other.close()

    def test_expired_standing_approval_does_not_fill_queue_forever(self):
        self.document["max_pending"] = 1
        self.document["controls"]["tunnel.create"]["mode"] = "standing"
        self.rails.policy = Policy(self.document)
        first = self.propose()
        self.now += 901
        second = self.propose()
        self.assertEqual(self.rails.inspect(first["request_id"])["state"], "cancelled")
        self.assertEqual(second["state"], "approved")

    def test_owner_can_reject_approved_request(self):
        row = self.propose()
        self.approve(row)
        result = self.rails.review("owner", [{"request_id": row["request_id"], "digest": row["digest"]}], approve=False)
        self.assertEqual(result[0]["state"], "rejected")
        self.rails.execute("operator", row["request_id"], self.provider)
        self.assertEqual(self.provider.creates, 0)

    def test_create_executes_only_persisted_reviewed_scope(self):
        row = self.propose()
        self.approve(row)
        original_audit = self.rails._audit
        def audit(actor, action, request_id, detail):
            original_audit(actor, action, request_id, detail)
            if action == "execution_started":
                changed = copy.deepcopy(self.document)
                changed["profiles"]["example"]["scope"]["organization_ids"] = ["org-other"]
                self.rails.policy = Policy(changed)
        self.rails._audit = audit
        result = self.rails.execute("operator", row["request_id"], self.provider)
        self.assertEqual(result["state"], "failed")
        self.assertEqual(self.provider.creates, 0)

    def test_known_provider_rejection_preserves_safe_reason(self):
        row = self.propose()
        self.approve(row)
        def denied(scope, marker):
            raise ProviderError("upstream_forbidden")
        self.provider.create = denied
        result = self.rails.execute("operator", row["request_id"], self.provider)
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["result"]["code"], "upstream_forbidden")


if __name__ == "__main__":
    unittest.main()
