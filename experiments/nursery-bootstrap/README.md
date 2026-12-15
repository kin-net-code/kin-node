# Portable Nursery bootstrap stages

**Proposed, not deployed.** These files are a separate additive experiment; they do
not replace H0/H1 or the existing tunnel. Capacity profiles are initial admission
assumptions, not discovered hardware or effective worker-controller settings.

## Identity staging

The human operator retains the existing account, login and recovery access.
Automation runs as separate, unprivileged system identities: admin, operator,
gateway and worker. At this stage even the admin identity has no delegated sudo
rights. No existing human account, SSH setting, tunnel profile, credential,
service or hypervisor is modified. Password locking is not a proof that every
possible login mechanism is disabled; verify actual authentication and sudo
policy before assigning a service or credential to these identities.

Use a trusted, root-controlled revision, the repository's pinned Ansible
toolchain and an operator-owned local inventory containing exactly one
`kin_stable` host. Never give a worker authority to invoke arbitrary Ansible
playbooks as root. The inventory and apply flag are safety checks, not an
authorization boundary.

```sh
ansible-playbook -i /protected/local-inventory.yml --check --ask-become-pass experiments/nursery-bootstrap/identities.yml
ansible-playbook -i /protected/local-inventory.yml --ask-become-pass -e kin_identity_bootstrap_authorized=true experiments/nursery-bootstrap/identities.yml
```

The first command is read-only preflight, not a prediction of every mutation.
The second stages accounts and owner-only state directories, verifies password
lock/group status, and does not activate anything. Verify an unchanged second
apply in an isolated fixture before any live apply. An interrupted or colliding
identity creation fails closed; inspect before reconciling. Do not automatically
delete accounts or state directories as rollback.

## Subsequent stages

- Capture sanitized definitions of existing services and compare the working
  deployment against pinned, root-owned code. Keep private inventory, auth
  files, machine identifiers and runtime state out of the public repository.
- Give a dedicated maintenance broker only fixed, reviewed, version-bound
  operations; no generic shell, editable root execution path or unrestricted
  passwordless Ansible. Verify effective sudo policy and service access.
- Run an operator-owned inference broker and scheduler independently of the
  restricted worker. Move the tunnel credential only through an approved
  custody operation, after the replacement path works. Never copy credentials
  into disposable guests.
- Test the new machine from clean installation with the same role revisions,
  portable inventory schema and independent acceptance checks. Benchmark
  admission limits, then verify job submission, result retrieval, guest reset,
  GPU load/residency, service restart and recovery. Preserve the existing host
  as the rollback path. Only cut over after verified acceptance.

The quad-core 24 GB profile initially admits two small offline guests with one
vCPU each, reserving two physical cores and at least 6 GiB of available RAM for
host operations. These are deliberately conservative starting settings. Do not
enable them until actual topology, free capacity and isolation are measured.
