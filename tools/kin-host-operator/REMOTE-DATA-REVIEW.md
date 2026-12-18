# Explicit remote-data review — prototype source

Review date: 15 December 2026. Scope: this source implementation and synthetic
local tests. This is not proof of a deployed authenticated transport or a grant
to send arbitrary private host data to another provider.

The product intentionally carries an authorised client's command to an owner
machine, and returns bounded command output and execution metadata to that same
authenticated client. This is the owner's explicitly requested general operator
capability. MCP is one adapter; a dedicated operation is not required for every
command. No analytics, callback, automatic model call or other recipient exists.

Transport credentials belong to the external authenticated launcher. The stdio
server does not acquire credentials, choose a remote recipient or open a network
listener. Arbitrary submitted commands inherit the operator account's actual
network and filesystem powers. That authority is intentional and must be
enrolled on the host; the current restricted workers receive no new rights.

Potential outbound content includes submitted code, relative working paths,
return codes, timestamps, command hashes and up to 16 KiB of combined output.
Command output may expose secrets if a command reads them. The runner does not
pretend to solve that with redaction. Keep prompts/arguments credential-free,
use an account that cannot read transport/admin secrets, and select outputs
that are appropriate for the connected client. Raw results stay out of public
Git. Storage stays private. The capacity repair retains all receipts by default
on the owner's local disk; each output remains bounded to 16 KiB. An explicit
positive retained-receipt ceiling is available. No automatic deletion, remote
archival or additional recipient is introduced. The operator must manage disk
capacity and retention without discarding uncertain results or retry identity.

The source review accepts these as the declared requirements of a prototype.
Live acceptance still needs inspection of the real authenticated route, its
allowed client and the chosen account, followed by a harmless marker readback.
No installed data boundary or production-release approval is asserted. The
current canonical gate has no mechanism to consume this review and continues
to report its explicit remote-data review requirement.
