# Hermes conversation bridge

This is separate from the existing VPS administration endpoint (`HERMES_API_URL`).
It runs pinned upstream Hermes in a fresh Python process for each text turn.
John prepares the exact existing prompt and history, authorizes MCP tools, executes
the existing tool guardrails, formats the reply, and keeps its database and scheduler.

The worker receives only a short-lived turn bearer. It calls John's private MCP
and provider callbacks; real provider keys and model failover stay in John's
`KeyRotator` and cascade. External MCP servers explicitly configured by the owner are also passed to the worker, with their tool allowlist and temporary config. No Hermes built-in shell, browser, cron, or memory toolset
is enabled. New capabilities should be explicitly added after parity testing.

Personality comes from the existing prompt loader and its active-speaker, custom
tone, group, skills, whitelist, and quoted-message context. A second SOUL.md is
intentionally not maintained: the worker disables loading host identity and memory
and receives John's composed prompt for each turn.

## Isolated Docker pilot

1. Create a new `.env` from `.env.example` in this checkout and fill fresh test
   credentials. Generate `HERMES_CHAT_KEY` with
   `node -e "console.log(require('node:crypto').randomBytes(32).toString('hex'))"`.
2. Use a separate test WhatsApp account and fresh data directories. Do not copy the
   original `.env`, WAHA sessions, data, or vault. The Compose project is
   `john-mustard-hermes`, with local host ports 3100 (WAHA), 4600 (John),
   21128 (9Router), and 8742 (optional administration tunnel).
3. With `CHAT_ENGINE=legacy`, run `docker compose --profile hermes up -d --build`.
   The bridge has no published host port. Check its logs for startup errors and
   verify the ordinary legacy flow before changing the engine.
4. Set `CHAT_ENGINE=hermes`, recreate the bot, and test text conversations. Audio,
   stickers/images, and documents deliberately select the existing legacy engine
   before any request starts. They are not yet migrated.
5. To roll back text reasoning, select Legacy in the dashboard; if no dashboard override has been set, set `CHAT_ENGINE=legacy` and recreate only the bot.
   Do not replay a turn whose mutation status is uncertain.

MCP supports stateless JSON responses at `/mcp` and the existing SSE endpoints.
Only discovery is public; execution requires an active bearer created by John's
chat handler. Tokens expire at the turn deadline and are revoked on completion.
They cannot be used with another SSE session. Calls within a turn are serialized.

## Validation limits

The source interface is pinned in `migration/hermes-runtime.json`. The native
Windows smoke test passed using Python 3.14.8 and actual AIAgent: two provider
callbacks, one MCP mutation, and a final response. Only the model was replaced by
a double; no WhatsApp account was connected. Provider callbacks support both JSON
and buffered SSE responses, as requested by native Hermes.

To rerun after installing pinned Hermes with `pip install -e '.[mcp]'` in a
separate Python 3.14 environment, run:

```powershell
node scripts/smoke-hermes.js .runtime/venv/Scripts/python.exe
```

The live container smoke test is pending until Docker is available. Actual model
behavior and WhatsApp parity still need an isolated test account. Do not cut over
production until those tests and the scenarios in MIGRATION.md pass.

The worker has a fresh session each turn; John supplies existing chat history.
Mailbox messages are returned as steering with the next tool result, or remain
queued for the next turn when no tool executes. Self-update/deploy is disabled by
default, and its scripts verify the migration repository remote and target branch.
