# Systems administration constitution

**Controls on rails: operator supplies intent; mechanism carries/enforces authority.**

**Cognition → intent → executor → buttons pushed → data returned → security scan → repeat.**

These are adopted local policy choices for Kin administration. External sources
inspire the engineering; they do not grant permission. This document states the
required contract, not proof that every control is deployed.

## Current boundary and evidence

| Status | What this documentation change establishes |
| --- | --- |
| Verified by source inspection | [The project README](../../README.md) defines H0/H1 configuration control as the current product boundary, not a running Kin service. The nursery files explicitly describe proposed or staged work. |
| Staged | This constitution and its source register; the [separately staged nursery identity role](https://github.com/kin-net-code/kin-node/blob/5dbbdc1eb4bbf7a19dba9214a5c97a5c587271c0/experiments/nursery-bootstrap/identities.yml), which assigns no sudo rights or services; proposed capacity, diskless-worker, and tunnel-lifecycle designs at that same revision. A file or passing simulation does not establish live enforcement. |
| Unknown without deployment evidence | Actual accepted host revision/level, effective account and socket permissions, supported service controls, measured capacity, provider credential scope, unattended GPU startup, live tunnel connectivity, and successful recovery. No live acceptance is asserted by this documentation change. |

The reviewed product baseline is `fcb7660711f3c36d2ea8bcaf3c02b7615a37561d`;
the separate nursery design snapshot is
`5dbbdc1eb4bbf7a19dba9214a5c97a5c587271c0`. These source revisions do not identify
an installed host release. Obtain that actual trusted revision when accepting a
deployment. Keep site identifiers, addresses, account bindings, secrets, and
detailed operation receipts in protected local configuration, outside the public repo.

## Policy clauses

### C01 — Standing authority

An authenticated operator supplies intent. A protected executor resolves the
applicable grant and enforces the allowed action, resource, parameters, and
limits before effects. Intent text cannot grant itself permission. Existing
owner-authorized tunnel creation and deletion may run autonomously within the
enrolled scope, without per-action confirmation; this grants no monetary spend
or access to another account. Request a new grant only when the required
authority is absent. Request-specific and bulk grants bind the exact actions
and their canonical digests; changed actions require fresh authorization or a
matching standing grant. Inspiration: [MCP-SECURITY-MODEL][mcp-model].

### C02 — Protected and disposable resources

Protect the physical host, durable data, human access, owner operating systems,
and management/recovery connections. A disposable cleanup path must reject
protected resources, its own required connection, unknown ownership, and active
dependencies. A broad standing create/delete grant never overrides this rule.
Use recorded immutable resource identities and ownership receipts; names and
tags alone are insufficient. Mark a guest disposable only after separating its
durable data. Inspiration: [SRE-RECOVERY][sre-recovery]; local tunnel design.

### C03 — The cognition loop is not an authority loop

The executor checks authority before the buttons are pushed. Credential custody
and privileged mechanisms stay in protected controls, separate from cognition
and the button-pusher. Jobs, retrieved documents, MCP results, and model output
are untrusted input: they cannot select arbitrary privileged commands, URLs,
credentials, policy, or identities. Scan returned data before the next cognitive
turn, preserve its provenance, and flag or quarantine suspect material. A clean
scan does not confer trust or authority; detection is imperfect and cannot
replace preventive enforcement. Inspiration: [MCP-SECURITY-MODEL][mcp-model]
and [MCP-SECURITY-PRACTICES][mcp-practices].

### C04 — Versioned changes and acceptance

Use a trusted revision, declared inventory, pinned tools, and controlled entry
points. Workload identities cannot edit privileged execution paths or run
arbitrary Ansible with administrator credentials. Check mode is incomplete
simulation; protect secret-bearing diffs. Exercise changes in a disposable
fixture where applicable, apply the smallest useful change, then run independent
read-only acceptance. Retain the prior version and a specific recovery action.
Inspiration: [ANSIBLE-CHECK][ansible-check], [ANSIBLE-BECOME][ansible-become],
and [SRE-CANARY][sre-canary].

### C05 — Service and credential boundaries

Use separate service identities, explicit writable paths, per-service
credentials, compatible isolation, and resource limits. Verify effective
permissions, including privileged sockets; service directives alone are not
proof of isolation. Keep administrator and tunnel credentials out of workers,
images, public files, and returned data. Supervise services independently of
interactive sessions. Restrict the GPU API to intended clients and verify
unattended startup; inference access grants no operating-system administration.
Inspiration: [SYSTEMD-EXEC][systemd-exec], [SYSTEMD-SERVICE][systemd-service],
[SYSTEMD-RESOURCE][systemd-resource], [OLLAMA-AUTH][ollama-auth], and
[OLLAMA-FAQ][ollama-faq].

### C06 — Bounded autonomous lifecycle

Enforce per-resource and aggregate capacity, deadlines, rate limits, bounded
retries, and provider quotas. Do not impose an arbitrary lifetime creation
count. Serialize conflicting effects, persist request/ownership receipts, and
make retry behavior explicit. Reconcile an uncertain effect against recorded
and provider state before replaying it; never blindly repeat uncertain
destructive operations. Dependency failure should pause or reject affected
work while preserving host responsiveness. Inspiration:
[SYSTEMD-RESOURCE][systemd-resource], [SYSTEMD-SERVICE][systemd-service], and
the local capacity/tunnel designs.

### C07 — Evidence and honest status

Record a request ID, actor, action/digest, protected target reference, source
revision, applicable grant, result, acceptance evidence, and recovery outcome.
Redact secret material. Distinguish source inspection, simulation, staging,
provider creation, runtime connectivity, and actual user-visible acceptance.
Use verified, staged, or unknown with the relevant evidence scope. A summary
or successful tool return cannot substitute for observed postconditions.
Inspiration: [SRE-CANARY][sre-canary], [SRE-RECOVERY][sre-recovery], and the
local H0/H1 acceptance contract.

### C08 — Recovery without cognition

Human access, stop controls, recovery instructions, and usable backups must
remain available without the agents, inference endpoint, or normal management
connection. Preserve the working recovery path until a replacement is accepted.
Keep a protected recovery copy outside the failure domain being recovered, and
periodically restore into a disposable environment. Alert when intervention is
useful; report routine success without demanding another approval.
Inspiration: [SRE-RECOVERY][sre-recovery].

## Operating runbook

1. **Observe.** Read the intended resource, current configuration/status,
   dependencies, available capacity, and protected-resource register. Capture
   private evidence; separate observed facts from assumptions.
2. **Resolve authority.** Match the authenticated identity and exact operation
   to a standing or request-bound grant. Check protected-resource exclusions
   before execution. Continue under existing authority; fail closed with a
   specific reason when it is absent or ambiguous.
3. **Prepare.** Record the revision, canonical action/digest, target, expected
   postcondition, prior state, and recovery action. Validate in an isolated
   fixture as needed. An inventory limit or Ansible apply flag is a safety
   check, not an authorization boundary.
4. **Execute.** Submit the typed operation through the protected mechanism,
   enforce limits and conflicting-operation locks, and persist the receipt.
   Credentials remain inside the control. Reconcile interrupted or uncertain
   operations before considering a retry.
5. **Return and accept.** Scan and label returned content before cognition
   resumes. Independently observe the postcondition and record its evidence.
   Keep unsuccessful or unverified work explicitly pending or failed.
6. **Recover and report.** On failure, stop expansion and use the prepared
   recovery path. Drain and retire only confirmed owned disposable resources.
   Do not automatically delete staged identities or durable state as rollback.
   Report what changed, what was verified, and what remains unknown.

### Evidence needed before claiming an operational capability

| Capability | Minimum useful acceptance evidence |
| --- | --- |
| Host configuration | Exact trusted revision, successful apply followed by the matching read-only acceptance, and observed node status. |
| Delegated execution | Denials for wrong identity, changed digest, forbidden action/target, and protected deletion; effective filesystem, credential, and socket separation. |
| Disposable guests | Measured admission limits, isolation and deadline/reset behavior, durable result retrieval, and host responsiveness under the admitted load. |
| Tunnel lifecycle | Simulated failure/duplicate cases plus an authorized sacrificial resource: create receipt, real MCP request/response, drain/delete receipt, and surviving management/recovery connectivity. Creation alone does not prove runtime or ChatGPT plugin availability. |
| GPU service | Intended-client network restriction, observed inference, bounded unavailable-endpoint behavior, and startup after unattended reboot. |
| Recovery | A usable independent access path and successful restoration of representative configuration/data, with observed outcome and duration. |

## Source provenance and maintenance

[SOURCES.json](SOURCES.json) preserves stable source IDs, six distinct source
families, local authority/context, and a clause-to-source map. External material
is inspiration, not an imported policy or permission grant. The cognition loop,
standing delegation, protected exclusions, and no-spend boundary are local
choices; their authority does not come from a vendor document.

To include or remove a source family, change its register status, retain its
IDs/history, audit affected clause mappings, and explicitly record any policy
change. Removing an inspiration does not automatically remove a control or
widen a grant. This register is informational and is not an executor policy
file. Moving documentation URLs are not frozen evidence: recheck relevant
versions before implementation. Quote no external text as local authority.

[sre-canary]: https://sre.google/workbook/canarying-releases/
[sre-recovery]: https://sre.google/sre-book/data-integrity/
[ansible-check]: https://docs.ansible.com/projects/ansible/latest/playbook_guide/playbooks_checkmode.html
[ansible-become]: https://docs.ansible.com/projects/ansible/latest/playbook_guide/playbooks_privilege_escalation.html
[systemd-exec]: https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html
[systemd-service]: https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html
[systemd-resource]: https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html
[ollama-auth]: https://docs.ollama.com/api/authentication
[ollama-faq]: https://docs.ollama.com/faq
[mcp-model]: https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/SECURITY.md
[mcp-practices]: https://modelcontextprotocol.io/specification/latest/basic/security_best_practices
