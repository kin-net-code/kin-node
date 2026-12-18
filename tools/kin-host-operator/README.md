# Kin Host Operator — command and recovery interface

This prototype runs shell commands through one configured operator identity.
Recovery controls address the observed 128-receipt outage and let the
administrator preempt tracked work and clear retained history. The reviewed
repair was installed through the existing owner-authorized route on
18 December 2026; its recovery controls are exposed and all 14 live API checks
passed. [Validation](VALIDATION.md) records that acceptance separately from the
65 local tests. The component remains a preview, with its manual remote-data
release gate unresolved.

| Tool | Purpose |
| --- | --- |
| `kin_host_exec` | Submit a command and stable request UUID; optional boolean `force` requests administrative preemption/admission. |
| `kin_host_job` | Read a receipt, output and exit code, including archived jobs. |
| `kin_host_cancel` | Cancel the named active job; preserve its receipt. |
| `kin_host_clear` | Archive terminal or acknowledged unknown history; accepts `{}` and never cancels work. |
| `kin_host_status` | Read active job identity, uncertainty, history counts and capacity. |

MCP and direct Python callers share `operator_core.HostOperator`; `server.py`
defines the tools. The existing adapter supplies the authenticated principal.
Commands retain the configured OS account's permissions. The standalone stdio
CLI refuses root launch; embedded deployments use their configured identity.
This component does not create accounts, configure sudo or widen another
worker's permissions.

## Force, cancel and clear

Use a new UUID for a new command and reuse its UUID/payload when retrying after a
lost response. `kin_host_exec` retains its existing command, relative cwd,
timeout and output-limit arguments, adding `force: true` when recovery is needed.

Force defaults to false. It validates the request and checks UUID deduplication
before changing active work. A duplicate returns the original job; conflicting
reuse fails. Retrying an old forced UUID cannot cancel a newer unrelated job.

For active tracked work, force requests cancellation and joins its worker before
starting the replacement. Admissions remain serialized across that interval;
status and readback stay available. Incomplete cleanup returns
`preemption_incomplete` without launching the replacement.

Force also overrides a finite retained-receipt ceiling and acknowledges earlier
unknown outcomes in the audit. Old receipts remain `unknown`: they are never
replayed or labelled successful. Historical unknown rows lack reliable process
identity, so acknowledgment does not prove an orphan stopped. The join guarantee
concerns the current tracked child, not detached processes or external effects.

Force preserves validation, authentication, timeout/output ceilings and durable
receipt writes. A failed ledger remains `ledger_write_uncertain`; force does
not bypass it.

`kin_host_cancel` targets one job ID. `kin_host_clear` takes an empty object and
atomically moves completed or acknowledged-unknown receipts into the private
archive. Running jobs and unacknowledged unknowns stay retained. Clear never
cancels work, so repeating it cannot kill a later command.

Archived jobs remain readable and suppress repeated request UUIDs across
restarts. Clearing frees retained-history capacity; it does not reclaim disk
space or erase execution evidence. Raw commands are not stored by the core;
bounded output can contain private data.

## Status and operational errors

There is one active slot and no queued backlog: `queued_jobs` is `0`. Status also
includes `busy`, `active_job_id`, `retained_jobs`, `archived_jobs`,
`unacknowledged_unknown_jobs`, `storage_failed`, `blocked_unknown`, `max_jobs`,
`retention_unlimited` and `capacity_full`.

| Error | Meaning |
| --- | --- |
| `operator_busy` | Normal admission found active work. |
| `capacity_full` | Normal admission reached a finite retained-history ceiling. |
| `restart_uncertain` | Prior unknown outcomes require explicit force acknowledgment. |
| `preemption_incomplete` | Tracked cleanup did not finish; replacement was not launched. |
| `ledger_write_uncertain` | Receipt persistence failed; further execution is blocked. |

Default retention is unlimited: `HostOperator(max_jobs=0)` or
`--max-retained-jobs 0`. A positive ceiling counts retained rows, not archived
rows or concurrent jobs. Duplicates remain readable when full; force admits a
new request and clear archives eligible rows. Disk history can keep growing.

Original `jobs` columns and canonical command hashes stay compatible.
`archived_jobs` keeps the same receipt fields; `job_admin` records force,
preemption, unknown acknowledgment and archival metadata separately.

## Run and connect

The core uses the Python standard library on Linux. From the repository root:

```sh
python3 -B -m unittest discover -s tools/kin-host-operator -p 'test_*.py' -v
```

For an authenticated stdio launcher, supply owner-chosen paths:

```sh
python3 tools/kin-host-operator/server.py \
  --state-dir "$KIN_OPERATOR_STATE" \
  --work-root "$KIN_OPERATOR_WORK" \
  --owner-stdio-grant
```

The state directory is private and durable. The work root selects relative
working directories, not filesystem confinement. The existing transport
authenticates callers. The core adds no public listener or privilege mechanism.

Command text is limited to 8192 UTF-8 bytes. The standard server permits at most
300 seconds and 16 KiB merged stdout/stderr per job; embedded callers can choose
tighter limits. Truncation is explicit. Normal shutdown cancels tracked work.
A running receipt left by process loss becomes unknown on restart and is never
automatically replayed.

## Pioneer installation and acceptance

`build_pioneer_repair.py` generates `repair_pioneer_capacity.py` from the adjacent
reviewed core/server and `repair_pioneer_template.py`. Rebuild after source edits:

```sh
python3 tools/kin-host-operator/build_pioneer_repair.py
```

The installer accepts the inspected original and capacity-only source hashes,
plus an already matching recovery build. It updates both known component copies,
backs up source and SQLite, and verifies original receipt rows. It uses the
existing administrator route and stops the operator service/socket around
replacement. Unrecognized source and running receipts are refused. Existing
unknown outcomes are preserved unchanged so the recovery API can be installed;
installation does not acknowledge them. A later explicit forced request records
that acknowledgment.

Rollback never overwrites newer receipts with an old database backup. Before
restoring an older core, it transactionally returns archived receipts to the
retained table so old UUIDs remain readable and deduplicated. A conflicting
receipt prevents that rollback and leaves the service stopped for inspection.

Recognized bridge/catalogue updates and the existing gateway reload have their
own verification. Installing core source does not prove that ChatGPT exposes
`force`, `kin_host_clear`, or typed errors; metadata refresh may still be needed.
See [VALIDATION.md](VALIDATION.md) for the recorded 18 December acceptance and
private evidence digests. Future installations still require a fresh command,
independent readback, duplicate suppression, tracked preemption and clear with
archived readback, together with effective OS identity and installed revision.
Gateway readiness alone proves none of these.

Parent work: [Sovereign Kin Operations](https://github.com/kin-net-code/kin-node/issues/5).
Interface references: [MCP tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools),
[stdio](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports),
and [OpenAI metadata refresh](https://developers.openai.com/plugins/deploy/connect-chatgpt).
