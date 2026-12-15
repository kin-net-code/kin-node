# Offline prototype review — 2026-12-14

**Do not deploy this archived prototype as-is.** It is not a service, MCP tool, or accepted configuration level. It does not authorize new network access. The remote worker remains offline/restricted.

The exported adapter.py is 10,193 bytes; SHA-256 7e3180210125a512fca1e0e54cd59cd9a1e618364daff8c3cdb6bf4a5dd396a5 was independently calculated from the export and verified again after Git round-trip. Original author reported 30 synthetic tests passing; independent test reproduction is pending.

The source has fixed API paths, an allowlisted model, no caller-controlled URL or raw options through the intended Adapter interface, strict JSON decoding, bounded response size and a process-wide concurrency lock. No actual local inventory addresses or credentials were found. The RFC1918 CIDRs are generic validation constants.

Before any installation:

- Align all bounds with model-catalog.yml; currently the prototype allows larger context, prompt and output limits and has a different wall deadline. Bind the deployment to the one operator-selected address and port, not simply any private IP. Keep the configuration outside the public checkout.
- Set explicit bounded keep_alive, capture the model digest and context length from the selected residency record, distinguish no GPU residency from a pass, and require nonempty output and positive evaluation count for the acceptance probe.
- A three-second socket read timeout may reject normal cold-model loading or generation. Use phase-aware timeouts with a separately supervised hard deadline. A timeout does not prove server-side generation stopped; avoid immediate retries or concurrent inference. Require a bounded reconciliation policy before reopening the queue.
- Check ordinary HTTP framing against the deployed Ollama version, especially valid chunked JSON responses. Keep total decoded byte limits and reject ambiguous framing. Mock the HTTP connection layer and exercise slow, truncated, malformed and oversized responses offline.
- Keep authentication, resource ceilings, deduplicated submit/result/cancel, state retention, audit redaction, external process supervision, and fixed egress enforcement in the broker layer. Cancellation must distinguish stopping the local client from confirmed cancellation of GPU work.
- Pin the reviewed model digest and check the actual server version/capabilities. The catalog is a declaration, not proof of installed models.
- Retain a separate owner-approved deployment and rollback step; do not modify H0/H1, the worker sandbox or existing services. Ansible preflights are not provisioning.

Reference contracts checked on 2026-12-14: https://docs.ollama.com/api/generate (timings in nanoseconds; keep_alive and think controls), https://docs.ollama.com/api/ps (digest, size, size_vram, context_length). Actual server compatibility, reachability and GPU utilization remain unverified.
