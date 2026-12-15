# RTX acceptance extension (experimental, not deployed)

This extension is additive to Kin Node H0/H1. It does not promote a configuration level, replace the existing tunnel, or grant an agent new host permissions. The running node must remain usable. The existing disposable-worker boundary and headless Codex workspace sandbox are separate capabilities.

## Full acceptance

1. The stable Ubuntu host and the existing tunnel, host, VM and Codex controllers report healthy.
2. An authorized, fixed-target inference broker reaches the operator-configured Ollama server. The initial model is qwen3:8b; loading is implicit in a bounded generation request, with a bounded keep-alive. No arbitrary network requests, pulls, model deletion, or shell are part of this interface.
3. ChatGPT submits a harmless, uniquely identified prompt through the actual MCP connection, gets a job ID, and independently retrieves the answer. Verify load_duration, eval_count, eval_duration and calculated tokens/sec. Inspect /api/ps for model size and GPU-resident size while loaded; corroborate GPU usage with local GPU telemetry if available. A reported model size is not proof of GPU execution. Record the actual measurements and exact model digest where available.
4. Repeat a warm request. Verify deduplication, cancellation/deadline semantics, bounded output, and stable host health. Do not mistake a local curl test, a mock, a queued task, or a running service for an end-to-end inference result.
5. Verify clean recreation of an owned offline guest; leave no idle guest running unnecessarily. Do not touch other VMs. Record accepted image digest and effective resource constraints.

## Configuration control

The repository is public. Only portable templates, playbooks, code, model aliases and non-sensitive evidence belong here. The real inventory addresses, account names, connection identity, authentication files, keys, environment secrets and credential-bearing unit definitions remain in protected local configuration (or an explicitly designated private repository). Never commit them, even on an experimental branch. Model weights are not committed. Existing deployed units and configuration were created during bootstrap; the proposed playbooks do not yet reproduce them. Capture sanitized declarative units and pinned source versions in Git during a separately authorized host-side inspection, and compare against actual state before applying. Do not copy runtime auth files.

The operator supplies inventory via a private file outside the checkout; see inventory.example.yml. Run host-preflight.yml on the stable host with its actual owning user, without sudo. The guest check must run from inside a verified owned disposable guest, with no network required. Neither playbook installs anything or restarts services. The guest identity file is a provisioning requirement, not an existing observed host property. Use the already-installed hypervisor/controller to build the guest and stage its inventory offline; do not enable host SSH or guest networking just to run Ansible.

Suggested next maintenance increment: capture sanitized live service definitions; stage and test a separately supervised inference broker with an exact, operator-owned destination policy and a one-job limit; add explicit MCP status/submit/result/cancel operations; then refresh tools and run acceptance. Network and privileged installation belong to the authorized host maintenance path, not the restricted Codex worker. Use a second controlled service rather than replacing a working tunnel or changing the worker's sandbox. A trusted private LAN with plaintext HTTP is not encrypted; do not transmit sensitive prompts on it.

Headless agents expose structured, bounded events to an owner-only viewer (live updates, color, session selection, scrollback and replay). Logs are not credentials or authority. Keep raw prompts and sensitive output out of routine service logs, and keep audit records bounded. No terminal emulator or inference is necessary for the viewer.

Operating-system updates, reboot and broad permission changes are separate acceptance stages. Preserve a recovery path and verify services after each change. The current working node is not evidence that the proposed playbooks have converged.
