# Automatic daily WIB WhatsApp context

Originally introduced on 2026-11-05 Asia/Jakarta as a 60-minute rolling window, updated on 2026-12-03 Asia/Jakarta per owner request:

- Each model request selects conversation turns from `00:00 WIB` of the current day, with a 30-minute midnight grace overlap (`min(start_of_today_wib, now - 1800)`) so active `23:55 -> 00:10 WIB` threads do not lose continuity, and caps retained non-system turns to the newest `MAX_DAILY_TURNS = 40` complete turns.
- The next message on a new WIB calendar day after at least 30 minutes since the previous session update creates a fresh native session (`john_daily_reset`) without `/new` or `/reset`.

Tasks, notes, reminders, Vault, skills and permanent memory never expire through
this policy. Conversations remain archived. John must not automatically search
old sessions to refill expired context; explicit requests can retrieve archives.

## Implementation

`john_hour` is a native ContextEngine selected through `context.engine` in both
profiles. It extends native compression and filters request copies through the
documented `select_context` hook before provider sanitization. Persisted history
is untouched by selection. Complete user/assistant/tool turns are retained to
avoid orphan tool results. System/persona/permanent memory remains. Expired,
unknown-age historical turns and compressed summaries are excluded. The executing
turn stays intact even if an active job takes longer than an hour.

Native message timestamps determine age. Newly completed in-memory turns without
timestamps in the supplied view receive a per-session observation timestamp;
occurrences distinguish identical repeated text. Compaction also filters its
input rather than summarizing expired turns back into context. CLI and cron
contexts are unaffected.

The pinned upstream intentionally never expires routed sessions by time.
`session_policy.py` adds a narrow host-launcher wrapper around the native
SessionLifecycleMixin decision for `gateway run`. On the next incoming message,
idle WhatsApp sessions get reason `john_idle_1h`; native SessionStore ends the old
row, creates the successor and updates routing. Active turn tokens and pending
recovery prevent abandoning ongoing work. Explicit suspension takes precedence.
No timer or unsolicited message is created. The wrapper is idempotent, leaves
upstream files untouched and is protected by upstream contract hashes.

## Verification and deployment

Tests cover exact time boundaries, active tasks, other platforms, summaries,
repeated text, tool-call pairing, real plugin discovery and the real provider
request-selection hook. A real SessionStore fixture test verifies a different
successor ID after idle and preservation of the original archived message.
Tests do not wait an hour or send production WhatsApp messages.

Deploy the committed host launcher and both plugins. Use native config set to
select `john_hour` in both homes and restart the gateway. Verify engine loading
in both actual profile scopes as well as WhatsApp connection health. For rollback,
select `compressor`, restore the prior host launcher and restart. Never roll back
session/business databases. Owner transport mappings remain shared independently
of this policy; see `OWNER_ROUTING.md`.

Activation checkpoint (2026-11-05 WIB): release `d007259` deployed; both real
profiles load `john_hour` and pass a read-only request-selection probe. Each
profile resolves the owner LID through exactly one route. The committed release
passed 128 native tests; gateway/dashboard active, WhatsApp connected. Fresh WA
response acceptance after the owner mapping repair remains unverified.
