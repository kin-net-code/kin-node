# Controls core review

## Status and evidence

Reviewed the ledger/policy core and narrow CLI provider as an **offline prototype**.
This review does not establish a deployed or authenticated control service.

Validation command:

```sh
python3 -m unittest -v test_rails.py test_provider.py
```

Observed result: **40 tests passed**: 25 ledger/policy tests and 15 provider/runner
tests. Provider tests use mocked responses. Runner tests launch local Python
fixtures only. No real tunnel API calls, live credentials, or deployment changes
were involved.

## Findings resolved

| Finding | Verified correction |
| --- | --- |
| A policy reload after claim validation could substitute a scope absent from the approved envelope. | Execution captures scope from the persisted envelope inside the claim transaction and revalidates before create. The exact reload regression now fails before any provider mutation. |
| Expired standing approvals could permanently fill the pending queue. | Fresh proposals retire expired or policy-invalid pending/approved intents before capacity checks. An approver can also reject an approved request. Running and unknown effects are not retired. |
| Provider parsing ignored unexpected tenant associations. | Create/get/delete response parsing now accepts absent or empty `tenant_ids` and rejects malformed or nonempty values. Mutation-response rejection remains an unknown outcome, never permission to replay. |

Tests also cover replay, conflicting request UUIDs, approval digest binding,
protected resources, observed scope drift, runtime-generation changes, persistent
stop state, interrupted operations, secret-safe errors, binary integrity, bounded
output/time, and process execution without a shell. Standing mode is tested;
queue capacity is not a lifetime creation allowance.

## Remaining boundaries

1. **Unknown-outcome reconciliation is not implemented.** Unknown operations
   intentionally block later mutations and runtime-state updates. Interruption
   recovery marks uncertainty; it does not resolve it. A guarded evidence-based
   resolution path is required for autonomous recovery. Do not claim upstream
   create idempotency or repeat an uncertain create automatically.

2. **Remote inspection and deletion are separate operations.** The provider
   checks expected associations, but another authorized administrator could
   change them between GET and DELETE. The inspected upstream delete interface
   identifies a tunnel solely by ID and exposes no conditional scope precondition.
   Local revalidation does not remove this remote race.

3. **Authentication and host isolation belong to the future composition layer.**
   It must authenticate actors, bind profiles to trusted providers, protect code,
   policy and ledger from requesters/workers, and isolate the admin secret. File
   mode/hash checks are not an OS sandbox and do not eliminate replacement races
   if another process can write trusted paths. Constructor settings and provider
   selection must never be tool arguments controlled by a requester.

4. **Runtime and recovery assertions need real supervisor evidence.** Runtime
   status/dependency values are trusted receipts, not process inspection.
   `recover_interrupted` requires proof that the older executor has stopped.
   Bootstrap must replace example recovery identifiers with real protected IDs
   and handle known aliases deliberately. Preserve service-returned IDs; do not
   invent alias canonicalization.

5. **Tenant semantics remain a live-compatibility check.** The reviewed management
   types expose tenant associations, but do not establish that every such
   association is implied by an allowed organization/workspace. This prototype
   therefore fails closed. If live responses contain derived tenant associations,
   investigate their authority mapping before changing that check.

## Primary interface references

- [Secure MCP Tunnel guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
- [Administrative CLI](https://github.com/openai/tunnel-client/blob/master/cmd/client/admin/tunnels_command.go)
- [Administrative HTTP client](https://github.com/openai/tunnel-client/blob/master/pkg/controlplane/admin/tunnel_client.go)
- [Management request/response types](https://github.com/openai/tunnel-client/blob/master/pkg/controlplane/admin/types.go)
- [Tunnel identifiers and protocol](https://github.com/openai/tunnel-client/blob/master/docs/protocol.md)
