# MCP job-finished wake-up experiment

Status: offline protocol core tested; not deployed. RTX acceptance takes
priority. This experiment does not modify any existing service or provision
a subscription.

The first event is kin.job.finished, filtered to one authorized UUID job
identifier. Its payload is only the ID and terminal state. The receiver
must retrieve and verify the existing job receipt before acting. A
notification never authorizes an action. There is no general prompt or log
forwarding.

Run from this directory:

    PYTHONDONTWRITEBYTECODE=1 python -m unittest -v

14 tests passed in an independent local Python environment. The two source
files were committed and their Git blob identities matched the tested bytes.
Tests use synthetic data and perform no network operations. The protocol core
covers event/schema construction, strict filtering, syntactic HTTPS callback
policy, deterministic subscription and event IDs, Standard Webhooks signing,
verification challenge generation and echo checks, and bounded delivery
classification.

## Deployment gate and next work

1. First finish and verify the actual RTX acceptance test; keep the existing
   tunnel and worker boundaries. Inspect the live adapter implementation and
   protocol negotiation through the supported maintenance path.
2. Integrate events capability discovery and events/list, events/subscribe,
   events/unsubscribe on the same authenticated endpoint. Authorize the
   specific job and principal on every relevant operation. For the first
   end-to-end test, use a reserved synthetic job ID and only a narrow terminal
   receipt. Do not add a general event injection tool.
3. Implement owner-protected persistent subscriptions, bounded expiry,
   single-use verification challenges, revocation and a durable deduplicated
   delivery outbox with finite retry/deadline limits. Keep keys and callback
   locators out of logs and Git. Candidate objects in the protocol core
   are unverified; never treat them as activated subscriptions.
4. Implement a separately tested transport: validate public DNS addresses
   on every connection, pin the actual connection to an approved resolved
   address, preserve TLS hostname verification, refuse redirects, and bound
   response size and time. The existing URL function is only syntactic
   policy; it is not SSRF protection. Use the actual verified callback host
   policy rather than a guessed hostname. Fail closed on missing authority.
5. Test all paths with simulated transport first, including restart,
   cancellation, expiry, unauthorized filters, duplicate/out-of-order events,
   malicious destinations, transient failures and revocation. Then stage an
   additive, reversible deployment with reviewed Ansible configuration.
6. Rescan the plugin and confirm event discovery. Use the supported user
   subscription flow in an eligible cloud conversation. Verify an actual
   signed challenge, delivery acknowledgement, receipt lookup and visible
   conversation wake without keyboard input. Measure the latency. Test that
   an unmatched event is not delivered and unsubscribe stops delivery.
   A successful HTTP acknowledgement alone is not a wake-up.
7. Keep the hourly fallback until the live end-to-end wake-up is proven.
   The first experiment must not turn into an unlimited self-triggering
   model loop. Stop on a real blocker or after one verified wake-up.

Reference: https://developers.openai.com/plugins/build/mcp-events

The official integration supports webhook delivery and may batch events.
This prototype deliberately has no actual network transport, database,
scheduler, live authorization, MCP handler or deployment. Those are gates,
not implied capabilities. Roll back the candidate by removing the additive
experiment; do not change the existing node to undo this offline work.
