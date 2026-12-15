# Autonomous tunnel lifecycle

Status: design brief; no tunnel, credential, role, service or connection has
been created by this document. Use only enrolled resources within their
owner's authorization. Geographic location is not an authorization grant.

## Management and runtime separation

OpenAI's tunnel lifecycle is organization-level, rather than project-level.
The management principal requires Tunnels Read and Manage and the documented
admin API credential for list/create/update/delete. Runtime principals need
Tunnels Read and Use and their own restricted runtime credentials. Prefer a
dedicated organization where supported; verify actual role and key scoping
before accepting a credential. Do not assume project or per-key tunnel
management isolation. Use the approved organization/workspace association
and do not expose either credential to workers. The Platform administrative
credential may have broader capabilities than tunnel management; keep it in a
dedicated protected provisioning broker, not the model, generic shell,
long-lived tunnel daemon, public repository or logs. Runtime credentials
remain separate and protected at the applicable relay.

A stable, already-approved MCP gateway can expose a typed resource inventory
and specifically approved operations across enrolled backends. New native
ChatGPT plugin creation, tool discovery and approval remain distinct platform
operations; do not bypass them or substitute an undocumented endpoint.
The same distinction applies to provisioning cloud resources, spending
money and obtaining access to third-party machines.

## Proposed management interface

- list/get managed tunnel metadata, status and health without secrets;
- create a tunnel with a closed request ID, registered resource ID and
  owner-approved association set;
- reconcile an uncertain creation using its recorded request/receipt;
- attach a runtime through the supported provisioning interface, verify
  its endpoint and health, and expose only approved resource operations;
- drain, stop and retire an owned disposable tunnel after verifying no
  dependencies require it.

There is no Kin-imposed lifetime creation count. Enforce actual provider
quotas, bounded concurrency, rate limits, budget and retry limits; stop
repeating requests on quota or authorization errors. Creating a tunnel
does not authorize a cloud purchase, another account or new resource
permissions. Routine creation and retirement within an existing grant do
not need repeated human approval.

The broker maintains durable ownership receipts, request IDs, immutable
provider IDs, state, dependents, and a protected recovery set. Names and
tags alone are not ownership. Deny deletion of the primary control or
recovery connections, unregistered resources, active dependencies and the
broker's own required path. Treat scope mismatch or uncertain ownership
as a stop condition. Prevent arbitrary URL, shell, credential, API path
and permission arguments. Keep request handling separate from secret
custody. Use deterministic validation, structured bounded receipts, a
kill switch, and restart/reconciliation tests. Never retry uncertain
destructive operations blindly.

## Deployment and acceptance

Version code, role declarations and Ansible templates. Keep actual
organization/workspace identifiers, inventory, runtime state and credential
references in protected configuration. Initial owner-side credential
enrollment is required unless an appropriate existing grant can be verified.
No secret should pass through a conversation.

After the existing RTX and callback acceptance work, stage a simulated
provider test covering duplicate creation, partial failures, denial of
protected deletion, rate limiting, authorization, and secret exclusion.
Through the supported management API, create one harmless test tunnel in
the authorized scope, configure a supervised runtime, verify an actual
MCP request and response, then drain and delete only that test tunnel.
Confirm that the existing recovery connection still works. Distinguish
provider creation from runtime connectivity and ChatGPT plugin availability.
Repeat using a separately enrolled remote worker when available. Record
actual receipts; this brief is not evidence of an operating broker.

References:
- https://github.com/openai/tunnel-client/blob/master/docs/permissions.md
- https://developers.openai.com/api/docs/guides/secure-mcp-tunnels
- https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt
