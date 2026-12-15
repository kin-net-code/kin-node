"""Controls on rails: durable intents, exact approvals and guarded execution.

This is an explicit-invocation core, not an authenticated server. The composition
boundary must authenticate actors and protect policy, code and database from
requesters. No credentials, arbitrary commands or network destinations enter
the request schema. Importing this module has no effects.
"""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import re
import sqlite3
import time
import uuid

from provider import ProviderError


class Denied(Exception):
    """Public fixed reason; never includes untrusted provider output."""


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def require(condition, reason):
    if not condition:
        raise Denied(reason)


class Policy:
    """Loaded by the trusted composition layer, never supplied in an intent."""
    def __init__(self, document):
        self._value = deepcopy(document)
        p = self._value
        require(set(p) == {"schema", "revision", "enabled", "requesters", "approvers",
                           "executors", "max_pending", "controls", "profiles"}, "policy_schema")
        require(p["schema"] == "kin.controls/1" and type(p["enabled"]) is bool, "policy_schema")
        require(type(p["revision"]) is str and 0 < len(p["revision"]) <= 80, "policy_revision")
        for role in ("requesters", "approvers", "executors"):
            require(type(p[role]) is list and bool(p[role]) and
                    all(type(x) is str and re.fullmatch(r"[a-z][a-z0-9_.:-]{0,63}", x)
                        for x in p[role]), "policy_actor")
        require(not set(p["requesters"]) & set(p["approvers"]), "separate_approval_identity")
        require(type(p["max_pending"]) is int and 1 <= p["max_pending"] <= 1024, "policy_capacity")
        require(type(p["controls"]) is dict and set(p["controls"]) ==
                {"tunnel.create", "tunnel.delete"}, "policy_controls")
        require(type(p["profiles"]) is dict and 1 <= len(p["profiles"]) <= 32, "policy_profiles")
        for name, profile in p["profiles"].items():
            require(type(name) is str and re.fullmatch(r"[a-z][a-z0-9-]{0,47}", name), "profile_name")
            require(set(profile) == {"scope", "protected_ids"}, "profile_schema")
            scope = profile["scope"]
            require(type(scope) is dict and set(scope) == {"organization_ids", "workspace_ids"}, "scope_schema")
            for key in scope:
                require(type(scope[key]) is list and len(scope[key]) <= 16 and
                        all(type(x) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", x)
                            for x in scope[key]) and len(set(scope[key])) == len(scope[key]), "scope_value")
            require(scope["organization_ids"] or scope["workspace_ids"], "empty_scope")
            require(type(profile["protected_ids"]) is list and
                    all(type(x) is str and re.fullmatch(r"tunnel_[A-Za-z0-9_-]{1,100}", x)
                        for x in profile["protected_ids"]), "protected_ids")
        for control in p["controls"].values():
            require(set(control) == {"mode", "profiles", "ttl_seconds"}, "control_schema")
            require(control["mode"] in ("standing", "review", "deny"), "control_mode")
            require(type(control["profiles"]) is list and
                    set(control["profiles"]) <= set(p["profiles"]), "control_profiles")
            require(type(control["ttl_seconds"]) is int and
                    1 <= control["ttl_seconds"] <= 86400, "control_expiry")
        self.hash = digest(p)

    def value(self):
        return deepcopy(self._value)

    def actor(self, actor, role):
        require(type(actor) is str and actor in self._value[role], "actor_denied")

    def check(self, control, profile):
        require(self._value["enabled"], "stopped")
        require(control in self._value["controls"], "unknown_control")
        rule = self._value["controls"][control]
        require(rule["mode"] != "deny" and profile in rule["profiles"], "control_denied")
        return deepcopy(rule)

    def scope(self, profile):
        require(profile in self._value["profiles"], "unknown_profile")
        return deepcopy(self._value["profiles"][profile]["scope"])

    def protected(self, provider_id):
        return any(provider_id in p["protected_ids"] for p in self._value["profiles"].values())


class Rails:
    """One trusted writer domain. SQLite transactions serialize claims/reviews.

    Actor strings are authenticated principals supplied by a trusted adapter,
    not fields accepted from a model. The database must be broker-owned 0600
    in a 0700 directory, outside all requester/worker filesystems.
    """
    def __init__(self, database, policy, *, clock=time.time):
        self.policy = policy
        self.clock = clock
        self.db = sqlite3.connect(database, timeout=3, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS requests (
          id TEXT PRIMARY KEY, payload TEXT NOT NULL, payload_hash TEXT NOT NULL,
          envelope TEXT NOT NULL, digest TEXT NOT NULL, policy_hash TEXT NOT NULL,
          expires REAL NOT NULL, state TEXT NOT NULL, actor TEXT NOT NULL,
          result TEXT, resource TEXT, approved_by TEXT);
        CREATE TABLE IF NOT EXISTS resources (
          handle TEXT PRIMARY KEY, provider_id TEXT UNIQUE NOT NULL,
          profile TEXT NOT NULL, scope TEXT NOT NULL, create_request TEXT UNIQUE NOT NULL,
          state TEXT NOT NULL, runtime_stopped INTEGER NOT NULL,
          dependencies INTEGER NOT NULL, generation INTEGER NOT NULL,
          FOREIGN KEY(create_request) REFERENCES requests(id));
        CREATE TABLE IF NOT EXISTS audit (
          seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
          actor TEXT NOT NULL, action TEXT NOT NULL, request_id TEXT,
          detail TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT OR IGNORE INTO settings VALUES ('stopped', 'false');
        """)

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _audit(self, actor, action, request_id, detail):
        self.db.execute("INSERT INTO audit(at,actor,action,request_id,detail) VALUES (?,?,?,?,?)",
                        (self.clock(), actor, action, request_id, canonical(detail)))

    def _row(self, request_id):
        row = self.db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
        require(row is not None, "unknown_request")
        return row

    def _active(self):
        require(self.db.execute("SELECT value FROM settings WHERE key='stopped'").fetchone()[0] == "false", "stopped")

    def _retire_stale(self):
        """Retain receipts while freeing capacity; never retire running/unknown effects."""
        rows = self.db.execute("SELECT * FROM requests WHERE state IN ('pending','approved')").fetchall()
        for row in rows:
            code = ("expired" if self.clock() >= row["expires"] else
                    "policy_changed" if row["policy_hash"] != self.policy.hash else None)
            if code:
                self.db.execute("UPDATE requests SET state='cancelled',result=? WHERE id=?",
                                (canonical({"code": code}), row["id"]))
                self._audit("system", "cancelled", row["id"], {"code": code})

    def _validate(self, row):
        self._active()
        require(row["policy_hash"] == self.policy.hash, "policy_changed")
        require(self.clock() < row["expires"], "expired")
        payload = json.loads(row["payload"])
        self.policy.check(payload["control"], payload["profile"])
        if payload["control"] == "tunnel.delete":
            resource = self.db.execute("SELECT * FROM resources WHERE handle=?", (payload["target"],)).fetchone()
            require(resource is not None and resource["state"] == "created", "resource_unavailable")
            require(resource["profile"] == payload["profile"], "profile_mismatch")
            require(resource["generation"] == payload["generation"], "resource_changed")
            require(not self.policy.protected(resource["provider_id"]), "protected_resource")
            require(resource["runtime_stopped"] == 1 and resource["dependencies"] == 0, "resource_in_use")
        return payload

    def propose(self, actor, request_id, control, profile, *, target=None):
        self.policy.actor(actor, "requesters")
        require(type(request_id) is str, "request_uuid")
        try:
            require(str(uuid.UUID(request_id)) == request_id, "request_uuid")
        except ValueError:
            raise Denied("request_uuid") from None
        require(control in ("tunnel.create", "tunnel.delete"), "unknown_control")
        require(type(profile) is str, "profile_name")
        require(target is None if control == "tunnel.create" else
                type(target) is str and re.fullmatch(r"res_[0-9a-f-]{36}", target), "target_schema")
        simple = {"control": control, "profile": profile, "target": target}
        with self.transaction():
            existing = self.db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
            if existing:
                require(existing["payload_hash"] == digest(simple), "request_id_conflict")
                return self.inspect(request_id)
            self._active()
            rule = self.policy.check(control, profile)
            self._retire_stale()
            count = self.db.execute("SELECT COUNT(*) FROM requests WHERE state IN ('pending','approved','running','unknown')").fetchone()[0]
            require(count < self.policy.value()["max_pending"], "queue_full")
            payload = dict(simple)
            if control == "tunnel.delete":
                resource = self.db.execute("SELECT * FROM resources WHERE handle=?", (target,)).fetchone()
                require(resource is not None, "unknown_resource")
                payload["generation"] = resource["generation"]
            now = self.clock()
            envelope = {"request_id": request_id, **payload, "policy_hash": self.policy.hash,
                        "scope": self.policy.scope(profile), "created_at": now,
                        "expires_at": now + rule["ttl_seconds"]}
            state = "approved" if rule["mode"] == "standing" else "pending"
            self.db.execute("INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (request_id, canonical(payload), digest(simple), canonical(envelope),
                             digest(envelope), self.policy.hash, envelope["expires_at"], state,
                             actor, None, None, "standing-policy" if state == "approved" else None))
            self._validate(self._row(request_id))
            self._audit(actor, "proposed", request_id, {"digest": digest(envelope), "state": state})
            return self.inspect(request_id)

    def inspect(self, request_id):
        row = self._row(request_id)
        return {"request_id": row["id"], "digest": row["digest"],
                "envelope": json.loads(row["envelope"]), "state": row["state"],
                "approved_by": row["approved_by"], "resource": row["resource"],
                "result": json.loads(row["result"]) if row["result"] else None}

    def review(self, actor, selections, *, approve):
        self.policy.actor(actor, "approvers")
        require(type(approve) is bool and type(selections) is list and
                1 <= len(selections) <= 100, "review_schema")
        require(all(type(x) is dict and set(x) == {"request_id", "digest"}
                    and type(x["request_id"]) is str and type(x["digest"]) is str
                    for x in selections), "review_schema")
        require(len({x["request_id"] for x in selections}) == len(selections), "duplicate_selection")
        with self.transaction():
            for choice in selections:
                row = self._row(choice["request_id"])
                require(row["digest"] == choice["digest"], "review_digest_mismatch")
                require(row["state"] == "pending" if approve else
                        row["state"] in ("pending", "approved"), "review_state")
                if approve:
                    self._validate(row)
            for choice in selections:
                state = "approved" if approve else "rejected"
                self.db.execute("UPDATE requests SET state=?,approved_by=? WHERE id=?",
                                (state, actor, choice["request_id"]))
                self._audit(actor, state, choice["request_id"], {"digest": choice["digest"]})
        return [self.inspect(x["request_id"]) for x in selections]

    def stop(self, actor):
        self.policy.actor(actor, "approvers")
        with self.transaction():
            self.db.execute("UPDATE settings SET value='true' WHERE key='stopped'")
            self._audit(actor, "stop", None, {"scope": "new execution; in-flight effects may already exist"})

    def resume(self, actor):
        self.policy.actor(actor, "approvers")
        with self.transaction():
            self.db.execute("UPDATE settings SET value='false' WHERE key='stopped'")
            self._audit(actor, "resume", None, {})

    def set_runtime_state(self, actor, handle, *, stopped, dependencies):
        """Trusted runtime supervisor receipt, not user/model-provided status."""
        self.policy.actor(actor, "executors")
        require(type(stopped) is bool and type(dependencies) is int and 0 <= dependencies <= 10000, "runtime_schema")
        with self.transaction():
            require(self.db.execute("SELECT 1 FROM requests WHERE state IN ('running','unknown') LIMIT 1").fetchone() is None, "operation_unresolved")
            row = self.db.execute("SELECT * FROM resources WHERE handle=?", (handle,)).fetchone()
            require(row is not None and row["state"] == "created", "resource_unavailable")
            self.db.execute("UPDATE resources SET runtime_stopped=?,dependencies=?,generation=generation+1 WHERE handle=?",
                            (int(stopped), dependencies, handle))
            self._audit(actor, "runtime_state", row["create_request"], {"stopped": stopped, "dependencies": dependencies})

    @staticmethod
    def _record(value, scope, expected_id=None, marker=None):
        require(type(value) is dict, "provider_record")
        rid = value.get("id")
        require(type(rid) is str and re.fullmatch(r"tunnel_[A-Za-z0-9_-]{1,100}", rid), "provider_id")
        require(expected_id is None or rid == expected_id, "provider_id_mismatch")
        for key, expected in scope.items():
            actual = value.get(key)
            require(type(actual) is list and all(type(x) is str for x in actual)
                    and len(set(actual)) == len(actual) and set(actual) == set(expected), "provider_scope_mismatch")
        if marker is not None:
            require(value.get("name") == marker, "provider_marker_mismatch")
        return rid

    def execute(self, actor, request_id, provider):
        self.policy.actor(actor, "executors")
        with self.transaction():
            row = self._row(request_id)
            if row["state"] in ("succeeded", "failed", "rejected", "cancelled", "unknown"):
                return self.inspect(request_id)
            require(row["state"] == "approved", "not_approved")
            payload = self._validate(row)
            scope = json.loads(row["envelope"])["scope"]
            require(self.db.execute("SELECT 1 FROM requests WHERE state IN ('running','unknown') LIMIT 1").fetchone() is None, "operation_unresolved")
            self.db.execute("UPDATE requests SET state='running' WHERE id=?", (request_id,))
            self._audit(actor, "execution_started", request_id, {"digest": row["digest"]})
        marker = "kin-" + request_id
        resource_handle = None
        mutation_started = False
        try:
            if payload["control"] == "tunnel.create":
                self._validate(self._row(request_id))
                mutation_started = True
                result = provider.create(scope, marker)
                provider_id = self._record(result, scope, marker=marker)
                require(not self.policy.protected(provider_id), "protected_resource")
                resource_handle = "res_" + request_id
            else:
                resource = self.db.execute("SELECT * FROM resources WHERE handle=?", (payload["target"],)).fetchone()
                provider_id = resource["provider_id"]
                self._record(provider.get(provider_id), scope, expected_id=provider_id)
                # Re-read revocation/policy immediately before the destructive call.
                self._validate(self._row(request_id))
                mutation_started = True
                result = provider.delete(provider_id)
                require(type(result) is dict and result.get("id") == provider_id and
                        result.get("deleted") is True, "provider_delete_receipt")
                resource_handle = resource["handle"]
            with self.transaction():
                if payload["control"] == "tunnel.create":
                    self.db.execute("INSERT INTO resources VALUES (?,?,?,?,?,?,?,?,?)",
                                    (resource_handle, provider_id, payload["profile"], canonical(scope),
                                     request_id, "created", 1, 0, 1))
                else:
                    self.db.execute("UPDATE resources SET state='deleted',generation=generation+1 WHERE handle=?", (resource_handle,))
                receipt = {"provider_id": provider_id, "effect": "record_created" if payload["control"] == "tunnel.create" else "record_deleted"}
                self.db.execute("UPDATE requests SET state='succeeded',result=?,resource=? WHERE id=?",
                                (canonical(receipt), resource_handle, request_id))
                self._audit(actor, "execution_succeeded", request_id, receipt)
        except Exception as error:
            # No raw exception text/provider body reaches the audit or caller.
            # A possibly committed mutation is never replayed automatically.
            uncertain = mutation_started and (not isinstance(error, ProviderError)
                                              or error.outcome_unknown)
            state = "unknown" if uncertain else "failed"
            code = error.code if isinstance(error, ProviderError) else (
                "reconcile_required" if uncertain else "precondition_failed")
            with self.transaction():
                self.db.execute("UPDATE requests SET state=?,result=? WHERE id=?",
                                (state, canonical({"code": code}), request_id))
                self._audit(actor, state, request_id, {"mutation_may_have_occurred": uncertain, "code": code})
        return self.inspect(request_id)

    def recover_interrupted(self, actor):
        """Only after the supervisor proves no older executor process exists."""
        self.policy.actor(actor, "executors")
        with self.transaction():
            rows = self.db.execute("SELECT id FROM requests WHERE state='running'").fetchall()
            for row in rows:
                self.db.execute("UPDATE requests SET state='unknown',result=? WHERE id=?",
                                (canonical({"code": "interrupted_reconcile_required"}), row["id"]))
                self._audit(actor, "interrupted", row["id"], {})
        return len(rows)

    def pending(self):
        return [self.inspect(row[0]) for row in self.db.execute(
            "SELECT id FROM requests WHERE state IN ('pending','approved','running','unknown') ORDER BY rowid LIMIT 100")]

    def receipts(self):
        return [dict(row) for row in self.db.execute("SELECT * FROM audit ORDER BY seq DESC LIMIT 200")]
