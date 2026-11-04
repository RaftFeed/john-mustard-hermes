# Sonnet primary, Gemini Flash High fallback

Owner selected Gemini 3.8 Flash High as John's fallback on 2026-11-05 WIB.
The authenticated 9Router model catalog verified the exact ID
`ag/gemini-3.8-flash-high`; the unsuffixed Flash model is not the configured backup.

Both default and owner profiles have:

- Primary `ag/claude-sonnet-4-6` via the local 9Router custom provider.
- One native `fallback_providers` entry: `ag/gemini-3.8-flash-high`, provider
  `custom`, local `/v1` base URL, `chat_completions` API mode, and credential
  reference `key_env: OPENAI_API_KEY`. No inline credential is stored.
- `agent.api_max_retries: 1` so Hermes moves to the configured fallback quickly
  instead of sleeping for the previous 600-second quota retry.

9Router still rotates accounts inside a model. The native Hermes chain now also
switches models when all Sonnet accounts are unavailable. A backup is not an
unlimited quota guarantee: Gemini has its own provider limits.

The live configurations were backed up privately and changed through the native
config setter. Provisioning declares the same policy for future installation.
The gateway was restarted; WhatsApp and the original John dashboard are active.

Verification: a tool-free, non-persisted synthetic AIAgent conversation started
on the real unavailable Sonnet endpoint and used the real configured fallback
chain. It reported fallback_activated=true, effective model
`ag/gemini-3.8-flash-high`, and response `FALLBACK_OK` in 3.6 seconds. This verified
actual native model switching, not merely direct access to Gemini. No WhatsApp
test message was sent. `npm test` passed after the provisioning change.
