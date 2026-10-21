# Native Hermes WhatsApp transport

John can now receive/send WhatsApp through Hermes' own Baileys bridge without
WAHA. This is an opt-in transport; existing deployments still default to WAHA.
The pinned upstream commit is `4e724ccad491be155fb7cbb8e64eaaee059bf80d`.

## Architecture

WhatsApp → official Hermes Baileys bridge → authenticated local proxy → John
intake → existing FIFO/debounce → fast command or Hermes conversation engine.
Outbound messages, reminders, and files use the same selected transport.

The Python Hermes messaging gateway is not started: John owns intake so commands,
scope/whitelist rules, scheduler, tools, and personality remain in place. Never run
another `/messages` consumer against this bridge. This stage replaces WAHA's
transport, not the remaining legacy audio/media reasoning path.

The upstream process binds only to its own container's loopback. The proxy exposes
port 3001 only inside the Docker network and requires a separate bearer secret of
at least 32 characters. It forwards only health, message polling, text/media sends,
and typing. `/webhook` is disabled while this transport is selected. No dependency
was added to John's npm package; Baileys dependencies live in the separate image.

Two checked patches on the pinned source expose socket identity in authenticated
health and allow typing to stop. The build fails if either patch no longer matches.
The upstream reply prefix is empty so John retains its own wording.

## Preserved contracts and limits

- Canonical John DM IDs remain `number@c.us`; Baileys receives `number@s.whatsapp.net`.
  Group IDs and LIDs retain their namespace. Sender display names never authorize
  an unknown native LID; the PN alternate or an explicit database mapping is needed.
- Direct messages need an explicit numeric allowlist; wildcards and malformed entries are rejected. Group messages retain John's existing
  mention/reply requirement and group ownership. Owner/bot echoes are ignored.
- Messages share persistent dedup and the existing one-second FIFO/debounce queue.
  `#` commands still execute deterministically through commands.js.
- Native media and quoted media come from a shared inbound cache, with realpath
  containment and a 30 MB read limit. The bot cannot read the session directory.
- Outgoing files are copied to a random temporary outbox name, sent as native image
  or document, and removed after completion. The proxy rejects paths outside it.
- Text reply IDs/mentions, image/document output, typing start/stop, and scheduler
  sends are adapted. Cached quoted content is available; the bridge cannot retrieve
  arbitrary historical attachments that are missing from its cache.
- `/messages` drains an in-memory upstream queue. A bridge restart, a lost polling
  response, or process failure before John accepts a batch can lose pending input.
  This does not provide durable exactly-once delivery. Ambiguous outbound failures
  are surfaced; the adaptor does not automatically replay sends.
- Baileys is an unofficial WhatsApp Web client. Pairing and compatibility with a
  real account must be verified before cutover. Upstream protocol updates can
  require another pinned version and renewed compatibility tests.

## Local configuration

Copy `.env.example` to the new repo's `.env` and fill the provider configuration,
`HERMES_CHAT_KEY`, and a new `HERMES_WHATSAPP_KEY` (32+ random characters). Keep
`ALLOWED_PHONE`/`WHITELIST_PHONE` explicit. Set `CHAT_ENGINE=hermes` for text pilot;
a saved dashboard engine selection takes precedence over that default.

Use the native override:

```sh
docker compose -f docker-compose.yml -f compose.hermes-whatsapp.yml --profile hermes config --quiet
docker compose -f docker-compose.yml -f compose.hermes-whatsapp.yml --profile hermes build whatsapp bot hermes-chat
```

The override selects Hermes transport and excludes WAHA. It does not publish the
bridge port. The main dashboard remains on the existing loopback bot port.

On a Linux VPS prepare private mounts before starting the bridge (UID 1000 is the
unprivileged Node user in its image):

```sh
mkdir -p hermes_whatsapp_session data/whatsapp/inbound data/whatsapp/outbox
sudo chown -R 1000:1000 hermes_whatsapp_session data/whatsapp/inbound
chmod 700 hermes_whatsapp_session data/whatsapp/inbound
```

Pair through the official bridge. Run this yourself in a private terminal, then
scan the QR from WhatsApp → Linked devices:

```sh
docker compose -f docker-compose.yml -f compose.hermes-whatsapp.yml run --rm --no-deps whatsapp node /opt/hermes/scripts/whatsapp-bridge/bridge.js --pair-only --session /session --mode bot
```

Once paired:

```sh
docker compose -f docker-compose.yml -f compose.hermes-whatsapp.yml --profile hermes up -d
```

For parallel staging use a separate WhatsApp number. When reusing the production
number, stop its old John/WAHA consumers before enabling this stack to prevent two
bots processing the same incoming chat. Do not copy WAHA session files into the
Hermes directory; pair a fresh linked session.

## Acceptance before VPS cutover

Back up the original configuration, database, skills, and vault. For a file copy,
stop its writers first and preserve SQLite WAL/SHM files together with the DB.
Keep the original repo and stack available for rollback.

Check real DM/group mention/group reply; reject unlisted DM and unmentioned group;
run `#ping`, task add/list/done; test voice note, photo, PDF, quoted attachment,
outbound image/document, mentions, progress, reminder delivery, and reconnect after
restart. Confirm there is one consumer and one reminder scheduler for the account.
Use a reversible test task/reminder and inspect the actual database and received
messages rather than relying on a model's confirmation.

Rollback: stop the new bot/scheduler/WhatsApp bridge first, then restore/start the
original deployment with its own configuration. Verify its paired session and
reminder status before resuming. Never operate both schedulers on the same account.

## Verification completed in this workspace

- Full npm test: 175 Node tests, module/runner self-tests, 4 Python bridge tests.
- Native transport integration: authenticated proxy, actual John parser/storage,
  group/DM/quoted identity, cache confinement, outbound staging, typing, dedup,
  and a polled `#add` processed without an LLM.
- Official pinned native helper/allowlist/reconnect suites passed after installing
  dependencies only under ignored `.runtime/upstream/.../scripts/whatsapp-bridge`.
- Both source patches applied to a temporary copy and passed Node syntax checking.
- Base and native-override Compose configurations validate.

Local Docker Desktop could not start because of its internal socket. Validation
continued on the VPS instead: all three ARM64 images built; 175 Node tests, four
Python bridge tests, native bridge startup/auth tests, and a cross-container Hermes
mutation smoke passed. See VPS_VALIDATION.md for scope and remaining cutover work.
Real WhatsApp pairing, live provider requests, data cutover, and production
acceptance remain pending. The old deployment is still running unchanged.

The native AIAgent smoke also still passes: two provider callbacks with a model
test double and one verified task mutation. This checks the reasoning bridge,
not an actual WhatsApp account.

Production cutover completed on 21 October 2026. Native WhatsApp reconnect, bot and
worker health, database integrity, media-cache write access, and an actual provider
request passed. The original bot/WAHA/scheduler are stopped and preserved for
rollback. Real user message/media/reminder acceptance remains pending. See
VPS_VALIDATION.md for the deployed overlay, backup location, and rollback procedure.
