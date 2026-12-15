# Silicon Nursery: offline Ollama probe prototype

Not deployed. Python 3.10+ standard library only; no installation, service
changes, downloads or network checks are part of this prototype. The tests
inject fake transports and fake HTTP connections; socket creation and DNS
lookup are patched to fail. Importing the adapter opens no sockets. The existing 45 synthetic tests
passed offline on 2026-12-15 with bytecode writes disabled (0 failures,
0 errors, 0 skips). No live endpoint, including localhost, was contacted.

Run offline from this directory:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -v
sha256sum -c SHA256SUMS
```

## Contract

`Adapter(transport, *, pinned_digest)` requires an operator-pinned SHA256
digest: exactly 64 lowercase hexadecimal characters without a prefix.
`generate(prompt, *, num_ctx=2048, num_predict=128)` returns an immutable
`Result`: text, eval_count, eval_duration (ns), tokens_per_second,
load_duration (ns), size and size_vram (bytes), digest and context_length.
Throughput is `eval_count * 1e9 / eval_duration`; eval_count must be 1 through
the requested prediction limit and eval_duration must be positive.
load_duration may be zero; both durations are bounded by 2**63 - 1.
Load timing is Ollama's reported model load duration, not network latency.
Residency is sampled after generation from exactly one matching model in
`GET /api/ps`; missing or duplicate entries fail the whole operation. The
models list is limited to 64 entries. The selected entry must have the pinned
digest and a context_length equal to the requested num_ctx. A generation
digest is optional, but must match if present. Size must be positive and at
most 2**63 - 1; size_vram must be between zero and size.

The fixed model is `qwen3:8b`. Generation uses only `POST /api/generate`,
`stream: false`, `think: false`, fixed `keep_alive: 120` (seconds), and the
two bounded numeric options.
No tags probe is implemented. Prompts must be strings of 1–8192 characters and at most 8192 UTF-8 bytes;
context is 256–2048 tokens and prediction is 1–128 tokens (integers only). Each response is capped at
262,144 bytes. Numeric booleans, invalid UTF-8, duplicate JSON keys, nonfinite
numbers, incomplete generations, inconsistent metrics and malformed required
fields fail closed. Responses must be UTF-8 JSON objects. Generated text
must be nonblank and valid UTF-8. Unknown response fields are discarded; thinking must be
absent or empty, and a visible `<think` marker in output is rejected. This is
not a semantic guarantee that a model never emits reasoning in ordinary text.
Generated text remains untrusted data: never execute it, interpret it as tool
instructions, or render it as unsanitized HTML.

One process-wide nonblocking lock covers generation and the residency read.
A competing call fails immediately. This does not coordinate other processes
or other Ollama clients. Failures expose fixed messages; the module does no
logging. Callers must not log prompts, outputs, credentials, local variables
or traceback context. No credentials are read or accepted. The injected
transport is trusted Python code implementing
`exchange(operation, body, deadline) -> bytes`; it receives `generate` with a
validated JSON request body, then `ps` with None, sharing one absolute
monotonic deadline. This interface is not a sandbox for arbitrary code.

## Future authorized host-side integration

The owner must supply the Windows Ollama numeric RFC1918 IPv4 address and port
from operator-managed inventory outside Git; the port must be 11434. The
operator must also provide the approved, independently verified model digest. No live endpoint is embedded.
The private address in the tests is synthetic and never contacted. After
separate authorization, the host integrator could construct
`Adapter(HttpTransport(inventory_host, inventory_port),
pinned_digest=approved_digest)` in a broker worker. Construction validates
configuration; network I/O occurs only when the transport exchanges requests.
The model must already be provisioned by the operator. Unsupported `think`
behavior or missing model errors must stop the probe; never fall back to a
different model, download, delete, restart or reconfigure anything.

Before enabling this transport, implement an isolated broker process with a
minimal environment, no secrets, no shell/tool access, bounded local IPC and
a single active worker. Silicon Nursery should submit only prompt/context/
prediction fields to that broker; it must not select targets, methods,
headers, paths or arbitrary Ollama options. Inventory is loaded at broker
startup and frozen for its lifetime. Protect inventory and IPC from model
output and untrusted clients. Enforce a fixed egress rule allowing only the
inventory address and port; deny other outbound traffic, including DNS.
The module uses `http.client`, which does not use proxy environment variables
or follow redirects. Only HTTP 200 JSON with identity encoding is accepted;
HTTP chunked framing is supported without enabling model streaming. The
parser validates hexadecimal chunk sizes, bounded chunk-header lines, chunk
extension syntax, CRLF delimiters and the terminating empty trailer section.
Trailers, malformed or truncated chunks, duplicate relevant headers, combined
Content-Length/Transfer-Encoding and transfer codings other than a sole
`chunked` are rejected. The 262,144-byte cap applies to each decoded body
and individual chunk size; it is not a total wire-byte limit. Content-Length
and close-delimited bodies are also accepted, with declared-length checking
and JSON validation. Chunk framing uses private stdlib HTTPResponse hooks,
so supported Python versions need explicit compatibility validation.

The module shares a 120-second monotonic deadline across generation and the
post-generation residency call. It starts after request validation and lock
acquisition. Connect and request-write timeouts are at most 3 seconds;
generation response timeouts are at most 110 seconds, and residency response
timeouts at most 3 seconds, always capped by the remaining shared deadline.
The response timeout is reset before each body read; it is not a cumulative
phase budget. Deadline checks occur around exchanges and during body reads. These checks are cooperative, NOT a hard wall-clock guarantee:
blocking writes, header reads, close-delimited reads and injected transports
can overrun it. The required hard deadline design is a supervisor that starts
its 120-second timer before worker launch, limits the IPC result size, polls until the
absolute deadline, then terminates/kills and reaps the worker on expiry.
Keep the admission slot occupied until the worker is reaped; return only a
sanitized timeout. A thread timeout is insufficient. The supervisor must also
enforce memory limits and no retry. This supervisor and OS egress policy are
not implemented here; this prototype is not production-ready without them.
Killing a client may not cancel work already running on Ollama: quarantine
the broker after a timeout until the operator confirms the server is idle.

HTTP over a trusted LAN is **not encrypted** and provides no server identity
verification. Use no sensitive prompts. Network isolation and operator
authorization are prerequisites, not protections supplied by this code.

## Initial harmless benchmark (future host execution only)

1. Confirm authorization, fixed inventory, existing model, idle server,
   isolated broker and egress rules. Record Ollama version and GPU identity
   locally without committing host inventory. Do not modify the service.
2. Send “List the integers from one to twenty, separated by spaces.” with
   context 2048 and prediction 128 once, then three sequential warm runs.
   Use the same prompt and options; do not unload or reload the model.
3. Record only run number, eval_count, eval_duration, derived tok/s,
   load_duration, size and size_vram. Compare the median warm throughput and
   inspect residency. First-run load timing is not necessarily a cold start.
   `size_vram / size` indicates reported residency, not GPU utilization or
   proof that every operation ran on the GPU. No GPU claim or throughput
   measurement has been made in this sandbox.
4. Stop on any error or timeout. Do not automatically retry, pull a model or
   change Windows/Ollama settings. Keep reports free of prompts and output.

## Rollback and limitations

For this offline artifact, rollback is removal of this new directory. A future
host integration should disable the caller, stop/reap its broker, restore the
previous application backend and remove only its dedicated egress rule.
Leave Windows Ollama, its models and other clients untouched. Restoring the
caller does not undo an inference already accepted by Ollama.

Synthetic tests verify parsing, bounds, transport policy and cooperative
deadline behavior, not real networking, GPU performance, Windows integration,
Ollama-version compatibility or process isolation. Output is buffered and
contains no raw response object. A model's actual tokenization/memory use can
vary, and a byte-limited prompt may exceed a small requested context. HTTP
header parsing also depends on stdlib limits; the future worker's memory and
wall-clock isolation must bound hostile-server behavior. The response size
cap applies separately to each of the two responses. There are no retries,
streaming, model-management actions or optional readiness probes.

`SHA256SUMS` covers adapter.py, test_adapter.py and this README; it excludes
itself to avoid a self-referential hash. The final handoff also identifies its
hash. Hashes establish artifact identity, not authenticity.
