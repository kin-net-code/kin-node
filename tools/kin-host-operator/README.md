# Kin Host Operator — provisional command interface

**Preview source, not an installed host capability.** Parent work:
[Sovereign Kin Operations](https://github.com/kin-net-code/kin-node/issues/5).

Provisional mechanisms must support useful authorised progress while dedicated
operations are still being built. This is the deliberately simple baseline:
arbitrary shell commands, executed by one configured non-root operator account,
through a stable MCP interface. A new script does not need a new MCP tool.

| Stable tool | Purpose |
| --- | --- |
| `kin_host_exec` | Submit a command and stable request UUID; return a job receipt. |
| `kin_host_job` | Read the retained status, bounded output and exit code. |
| `kin_host_cancel` | Cancel the owned process group; keep the receipt. |
| `kin_host_status` | Inspect availability, uncertainty and ledger capacity. |

The tool definitions live in `server.py`. MCP and direct Python callers use
the same `operator_core.HostOperator` API. This does not add privileges to the
offline VM, the restricted Codex worker, or an inference model.

## What the prototype actually grants

The stdio launcher's authenticated client receives command execution with the
OS permissions of the server account. Commands are not restricted to an allowlist.
The working-directory root is a convenience for request paths, not filesystem
confinement: shell commands can access whatever that account can access. Network
access is likewise the account's actual network access; the runner does not
install network restrictions or grant additional access.

The CLI refuses root. It neither creates an account nor configures sudo. The
owner must choose the intended non-root operator identity and its existing
access. A dedicated identity keeps human files and transport credentials out of
its reach; claiming such separation requires checking the real deployment.
The authentication/tunnel process must keep credentials outside this server's
account and process. Do not put credentials in tool arguments or commands.

## Run and connect

Python 3.12.16 on Linux is the tested runtime; no packages or models are downloaded.
Run the tests from the repository root:

```sh
python3 -B -m unittest discover -s tools/kin-host-operator -p 'test_*.py' -v
```

For an authenticated private stdio MCP launcher, use the reviewed checkout's
`server.py` as the subprocess command. Supply owner-chosen paths locally:

```sh
python3 tools/kin-host-operator/server.py \
  --state-dir "$KIN_OPERATOR_STATE" \
  --work-root "$KIN_OPERATOR_WORK" \
  --owner-stdio-grant
```

`KIN_OPERATOR_STATE` must identify private durable state owned by that account;
`KIN_OPERATOR_WORK` must identify an existing work directory. These are local
operator configuration, never values to paste into public Git. The flag is an
explicit launch acknowledgement, not authentication. Only an already authorised
client may hold the pipe. There is no HTTP listener, credential store, tunnel
creation, automatic registration, service installation or self-update here.

OpenAI documents Secure MCP Tunnel support for private stdio servers. Preserve
the existing connection and its recovery path when attaching this backend. If
the existing adapter supports composition, its authenticated route can instead
inject the principal into `Adapter` and register the same tool definitions.
No current adapter composition API or live installation was available to this
research workspace; do not invent its private configuration or overwrite it.

After the tools are installed and actually advertised, ChatGPT may require its
documented metadata refresh. Changing commands behind this stable schema does
not require adding tools. Platform approvals and subscriptions are separate
controls and are not bypassed by this runner.

## Job behaviour

- One active command; command text at most 8192 UTF-8 bytes; maximum timeout
  300 seconds; retained output at most 16 KiB per job. Stdout and stderr are
  merged. Truncation is explicit; output may still contain sensitive data.
- Private SQLite receipts store request/command hashes, relative cwd, timing,
  status and bounded output. Raw command text is not persisted by the runner.
  Hashes are not a guarantee against guessing low-entropy commands.
- Same request UUID and payload returns the existing receipt, including after
  a normal restart. Conflicting reuse fails. An interrupted running receipt
  becomes `unknown`; it is never automatically replayed.
- Completed receipts do not limit the number of commands the service can run
  over its lifetime. By default it retains all receipts on private local disk:
  `HostOperator(max_jobs=0)` or `--max-retained-jobs 0`. One command at a time,
  runtime limits and each receipt's output limit still apply. Disk history can
  grow; this prototype does not delete, evict or automatically archive receipts.
  An owner who needs a finite ceiling can set `--max-retained-jobs N` (or
  `max_jobs=N` when embedding the API). At that ceiling, `kin_host_status`
  reports `capacity_full: true` and a fresh command returns `capacity_full`.
  Duplicate request IDs still return their retained receipts even when full.
  `max_jobs: 0` and `retention_unlimited: true` identify unlimited history.
- Cancellation and timeouts stop the owned process group on a best-effort
  basis. Commands can deliberately detach or affect external systems. The
  runner is not a sandbox, rollback engine or cgroup supervisor.
- EOF or normal shutdown cancels the active command. This is a provisional
  session service, not a claim that jobs survive loss of their operator process.
  Keep persistent service deployment and crash recovery as explicit later work.

### Receipt capacity recovery

The earlier prototype stopped accepting commands after 128 completed requests.
This was a lifetime history cap, not a concurrent-job limit. Selectively adopting
a capacity regression test fixes the observed outage while preserving the
existing ledger, retry identity and execution constraints. Automatic archival
and an operator reconciliation API remain deferred.

No database migration is required. Stop an idle launcher, retain a consistent
backup of its private ledger and source, then restart the updated runner against
that same ledger with `max_jobs=0` (the new default). Embedded launchers that
explicitly pass a finite limit must update that argument separately. Do not
delete rows or reset the ledger: that would permit old request IDs to execute
again. Verify the new status, an old receipt, and a fresh command. Restore the
previous source if acceptance fails; the original receipt data remains intact.

For the specific Pioneer installation inspected on 18 December 2026,
`repair_pioneer_capacity.py` is a fingerprint-bound administrator repair. It
updates both known component copies, preserves the effective bridge import
path, backs up source and SQLite, and checks that every original receipt is
unchanged. It refuses active or uncertain work and unrecognized source. The
embedded transformations produce the same core/server files tested here; the
compression only permits delivery through the existing workspace courier.
The script must run through the owner's existing local sudo route. Staging it
in the restricted courier workspace does not execute it or widen that worker's
authority. Verify new admission through the authenticated MCP route afterward.

## Acceptance and graduation

Local tests exercise real harmless commands and the MCP stdio path. They do not
prove the commands ran on a remote VM host. Host acceptance requires a fresh
marker submitted through ChatGPT's exposed `kin_host_exec`, independently read
with `kin_host_job`, a duplicate-request check and bounded cancellation, with
the installed revision and operator identity recorded privately. Keep host
availability, execution success and the job's actual intended outcome distinct.

Useful repeated commands can graduate into dedicated controls incrementally.
Their migration is not a prerequisite for running ordinary authorised prototype
commands. Privileged/root maintenance still uses the separately authorised,
version-bound administrator route. This preview does not change H0/H1, the
working tunnel, current services, accounts, schedules or inference acceptance.

## Sources

- [MCP tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
- [MCP stdio](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)
- [MCP lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)
- [OpenAI connection and metadata refresh](https://developers.openai.com/plugins/deploy/connect-chatgpt)

These sources describe interoperability. The owner's grant supplies authority.
