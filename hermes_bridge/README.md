# Hermes conversation bridge

Hermes is the only conversation runtime for John. Node prepares scoped context,
serves tools through authenticated MCP, formats verified results and retains the
existing database, scheduler and WhatsApp transport. Model selection, API-key
rotation and provider fallback remain in John's callback; workers receive only
a short-lived turn bearer, never provider keys.

## Tools and media

Text, images, videos, documents and voice notes use the same conversation bridge.
`analyzeAttachment` reads a registered turn attachment through a tools-disabled
model request, returning untrusted observations/transcription to Hermes. Raw media
stays in the Node turn closure, not the bridge prompt, session database or logs.
Attachment IDs cannot be used across turns and expire at completion. Supported
images/video/audio/PDF/text are limited to two inputs of 10 MiB each, two analyses per
turn, 2000 question characters and 12000 output characters.

Basic owner-native mode enables isolated SSH terminal, files, planning and skills.
Advanced owner mode runs the pinned agent inside the unprivileged workspace with
browser, persistent sessions/project memory and bounded delegation. Groups and
non-owner DMs do not receive these capabilities. See ../docs/AGENTIC.md for setup.

The administration endpoint `HERMES_API_URL` is a separate owner-only tool backend,
not a chat engine selection. It does not grant the native workspace host access.
Personal tasks, reminders, notes and logbook remain authoritative in John SQLite.

## Configuration and recovery

Configure `HERMES_CHAT_URL`, `HERMES_CHAT_KEY` and `JOHN_CALLBACK_URL` privately.
Missing bridge configuration fails explicitly. Old engine settings are normalized
to Hermes; dashboard shows one runtime and configuration status, not a health claim.
Rollback uses the previous verified code/image through normal CI/CD. Do not replay
a turn whose effects are uncertain. There is no automatic legacy engine fallback.

MCP execution requires an active turn bearer with caller-scoped declarations.
Tokens expire at the deadline, are revoked at completion and cannot cross SSE
sessions. Calls within a turn are serialized. Background jobs cannot send DMs;
reports go through John's notifier to the originating owner.

## Verification

`npm test` covers Node behavior, runner and bridge tests. `scripts/smoke-hermes.js`
uses actual pinned AIAgent with a model double. `scripts/test-agentic-runtime.py`
runs in the provisioned bridge and checks native/advanced workspace capabilities.
Model-double checks do not establish live model transcription quality or WhatsApp
parity. Record executed results separately from live-provider/transport acceptance.
