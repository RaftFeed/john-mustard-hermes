# Model latency cooldown

As of 2026-11-13 WIB, exact `ag/gemini-3.8-flash-low` and
`ag/gemini-3.8-flash-high` on the managed router
endpoints is exempt from this model-level policy, including stale persisted
model bans. Its account-level policy lives in [router/ACTIVATION.md](router/ACTIVATION.md):
45s meaningful-first-response timeout, fixed three-hour account cooldown,
same-model rotation and at most two slow attempts per request. The remainder of
this document describes the retained policy for other models.

Approved policy (2026-11-05 WIB): a native 9Router model call that stalls for
120 seconds is flagged for three hours. A new incident after expiry but within
48 hours of the previous incident raises cooldown to 24 hours. After 48 hours
without an incident, the next cooldown is three hours again. Concurrent stale
attempts during an existing cooldown do not extend it.

`scripts/model_latency.py` installs a host shim through `host_runtime.py`; the
pinned upstream files are not edited. Upstream contracts for the patched symbols
are hash-checked before startup. This policy applies to the VPS gateway, including
restricted chats, owner chats, cron and native higher-model workers. Standalone
CLI invocations and OpenCode are outside this policy.

Managed endpoints are `http://127.0.0.1:20128/v1`,
`http://localhost:20128/v1` and `https://ai.raftfeed.dev/v1`; they share the same
canonical cooldown key. A cooldown is scoped to that endpoint
and requested model ID, across all accounts in the normal 9Router pool. It is
not a ban on an individual OAuth account or on a provider's other models.

The policy caps native streaming silence detection and non-streaming response
wait at 120s. Streaming uses the native chunk-progress detector: a long stream
with continued chunks is not flagged just for lasting over two minutes. A native
stale abort records the incident and prevents hidden same-model stream reconnects.
The native outer retry/fallback machinery then selects the existing next eligible
model. A fresh conversation also checks the shared cooldown before making a call;
cooled fallback candidates are skipped without permanently rejecting them in the
session. Native recovery may still incur a short backoff before switching.

Tool execution time, total multi-step conversation time, ordinary 400/401/429/503
errors, and a user's early interruption are not latency incidents. No tools or
entire turns are replayed by the shim. Existing native partial-stream and tool-call
validation remains authoritative. If every configured candidate is unavailable,
native recovery reports failure; it does not silently ignore cooldowns. Existing
availability fallback order and Low/higher-model choices remain unchanged.

State: `HERMES_HOME/runtime/model-latency.sqlite` in the primary gateway home,
shared with routed profiles in the same process. SQLite transactions serialize
concurrent updates; wall-clock expiries survive process restarts. The private
file stores hashed endpoint/model keys, expiry, incident time and strike count;
no credentials, prompts or chat identities. The gateway log records model and
cooldown duration. Clearing this dedicated database while the gateway is stopped
resets latency history; business databases must not be touched.

Verification includes persistent expiry/escalation, model/endpoint isolation,
native stream/non-stream hooks, and a real native conversation against local SSE
fixtures. That fixture sends keepalive comments without model output, verifies a
single stalled-model request then healthy fallback, and verifies a second fresh
agent skips the cooled primary. The fixture uses a shortened timeout, dummy key,
no tools, no persistence and no WhatsApp delivery. It is not a latency benchmark.

Operational rollback: restore the previous task-owned launcher/shim/lock files
from the deployment backup and restart the gateway. Retain other live John code,
SOUL, sessions, cron and business data. A full older code release can discard
independent changes made through WhatsApp and must not be substituted blindly.
