# Controls on rails — first implementation slice

Tracking: [kin-node #3](https://github.com/kin-net-code/kin-node/issues/3).
Status: implemented and tested offline; no deployed broker, authenticated console,
credential enrollment or live tunnel mutation. Existing host services are untouched.

**Controls on rails: the operator supplies intent; the mechanism carries and
enforces authority.**

Cognition → intent → executor → buttons pushed → data returned → security scan → repeat.

The first controls create and retire owned MCP tunnel **records**. Runtime
supervision, usable MCP connections and ChatGPT plugin discovery are separate
acceptance outcomes. An approved record is not a generic shell or network proxy.

## Working core

`rails.py` implements a SQLite request ledger. A requester names a closed control,
registered profile, UUID and (for deletion) broker-issued resource handle. Policy
and actual provider associations are trusted constructor inputs. Request data
cannot choose the actor, credentials, executable, endpoint, arbitrary command or
organization/workspace associations.

The stored envelope includes the exact action, scope, resource generation, policy
digest and expiry. `review` accepts a batch of exact request ID/digest pairs and
commits all decisions atomically. It supports approval and rejection; approved
requests can also be rejected before execution. Standing grants use the same
enforcement path without asking for an individual review. The example is in
review mode to demonstrate the interaction; an enrolled owner grant can choose
standing mode. The source example is not an installed policy.

Claims are serialized. Repeated identical UUIDs return the retained operation;
conflicting UUID reuse fails. Approved scope is frozen in the envelope. Policy
changes invalidate approvals. Expired or superseded unstarted requests are
terminalized when admitting fresh work, so they cannot permanently consume the
pending queue. The queue limit is an operational bound, not a lifetime creation
count. Completed receipts and deletion tombstones survive process restart.

Owned records carry the returned provider ID, exact scope and creating request.
Deletion checks ownership, protected identifiers, runtime/dependency status,
resource generation and current remote scope. Names alone establish no ownership.
The trusted runtime supervisor must supply real stop/dependency evidence; this
core does not inspect processes. There is no adoption-by-name endpoint.

`provider.py` wraps the supported official `tunnel-client admin` interface. The
trusted operator supplies a verified binary path/digest and a protected credential
file reference. Calls use an argument vector without a shell, a fixed HTTPS
control plane, minimal environment, time/output bounds, exact response validation
and sanitized error codes. Neither a raw key nor arbitrary subprocess output is
returned to the model. No retry occurs inside this adapter. Its SHA-256 check
compares installed bytes to the operator's pin; it is not independent proof of
release provenance or protection against a privileged filesystem writer.

`review.py` renders the exact pending envelopes as a small offline review page:
batch selection, expandable details and a downloadable selection packet. This is
a review aid, not an authenticated approval service. An authenticated owner
adapter must submit the selected IDs/digests to `Rails.review`. A downloaded JSON
file, click or displayed badge does not independently grant authority.

## Execute the checks

Python 3.11+ standard library, no downloaded runtime dependencies:

```sh
cd experiments/controls
python3 -B -m unittest discover -p 'test_*.py' -v
```

Tests use synthetic policies, temporary databases, fake provider responses and
local bounded subprocess fixtures. They exercise approval binding, unauthorized
actors, replay, concurrent database claims, expiry, policy changes, ownership,
protected resources, dependencies, scope drift, uncertain outcomes, restart,
sanitized failures and the supported CLI contract. They prove these behaviors
locally; they do not prove host isolation or a live Platform grant.

## Deployment blockers and residual limits

1. **Authenticated composition boundary:** expose requester and human-review
   routes separately; derive principals from trusted authentication, never a
   body field. The execution adapter binds each profile to its fixed provider.
   Workload identities cannot import this core in the privileged process, write
   policy/state/code, or access admin credentials. Core actor strings alone do
   not create this separation.
2. **Protected installation:** install broker-owned state (directory 0700, DB
   0600), code and pinned policy, with independent recovery access. Use systemd
   credentials or equivalent protected files, not a model-visible environment.
   Validate the real protected tunnel IDs and aliases. Ansible must run from a
   trusted revision; worker-writable playbooks plus `become` constitute broad
   administration authority.
3. **Unknown-outcome reconciliation:** a timeout, malformed success, crash or
   lost response after a possible mutation becomes `unknown`, blocks further
   mutations and is never automatically replayed. A guarded reconciliation and
   evidence-bound resolution path is still required. `recover_interrupted`
   only marks unresolved attempts; the supervisor must first fence old executors.
4. **Remote coordination:** upstream get-then-delete is not atomic. Another
   administrator can change remote associations between calls. Coordinate all
   writers of broker-owned records; this code does not claim conditional delete
   support that the reviewed provider interface lacks.
5. **Storage, custody and recovery:** choose retention/archival and disk quotas,
   rotate credentials, and test restoring policy/ledger plus human recovery on a
   disposable system. The SQLite audit is a useful local event log, not a
   cryptographically protected append-only evidence store.
6. **Return-data screening:** the first adapter admits only narrow structured
   receipts and fixed error codes. A general content/malware/prompt-injection
   screening service for email, calls or arbitrary tool results is not built.
   Screening must retain provenance/untrusted labels and cannot grant authority.

After those prerequisites, test one disposable tunnel end to end: create its
record, run exactly one supervised runtime, make a real safe MCP call, retire
only the owned test resource, and confirm the protected connection still works.
Keep lifecycle receipts separate from runtime and product-connection evidence.

## Recovery and removal

`stop` persists a halt to new claims; an already in-flight request may have
reached the provider. It is not a remote transactional abort. Preserve uncertain
effects until reconciled. `resume` requires the authenticated approver identity.
Do not delete the database to clear an unknown outcome: that loses ownership.

This preview installs and starts nothing. Rollback of the development change is
removal of this additive directory and its dedicated workflow. Once deployed,
rollback needs an exact prior release, schema compatibility and an independent
recovery path; deployment must not silently reuse this development-only recipe.

See the [administration constitution](../../docs/administration/CONSTITUTION.md)
and its source register. Sources inform local engineering decisions; citations
and repository presence do not install controls or grant permissions.
