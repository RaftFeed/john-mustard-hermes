# Flash model defaults and higher-model escalation

Owner subsequently selected Flash High on 2026-11-13 WIB. Versioned default is
High and both tiers share the same account fallback policy. Release `be9960f` is
active, both live defaults are High and native High probe passed in 22.53s.
Detailed evidence is in PROJECT_CONTEXT.md; Low checkpoints below are historical.

Verified 2026-11-13 WIB: both live profiles again use Flash Low; all other config
values are unchanged. Account-level slow-response rotation is active in the
persisted Coolify router runtime. See [router/ACTIVATION.md](router/ACTIVATION.md)
for the 45s timeout, fixed three-hour account cooldown, two-slow-attempt bound and
actual activation evidence. Historical checkpoints below predate this readback.

Owner selected Gemini 3.8 Flash Low as the DEFAULT on 2026-11-05 WIB, with
automatic complexity checks and native higher-model delegation.
The authenticated 9Router model catalog verified the exact ID
`ag/gemini-3.8-flash-low`; the unsuffixed Flash model is not the default.

Both default and owner profiles have:

- Primary `ag/gemini-3.8-flash-low` through the local 9Router custom provider.
- Availability fallback: Flash High, then Claude Sonnet 4.6 if available. Entries
  use `key_env: OPENAI_API_KEY`, never inline credentials.
- Reasoning escalation: native `delegate_task` is pinned to Flash High with
  Sonnet as its fallback. A higher-model worker does not silently fall back to Low.
- `agent.api_max_retries: 1` so Hermes moves to the configured fallback quickly
  instead of sleeping for the previous 600-second quota retry.

9Router still rotates accounts inside a model. The native Hermes chain also
switches models when the primary is unavailable. A backup is not an
unlimited quota guarantee: Gemini has its own provider limits.

The live configurations were backed up privately and changed through the native
config setter. Provisioning declares the same policy for future installation.
See `model_tiers.json` for the canonical non-secret settings and
`MODEL_ESCALATION.md` for decision policy, test evidence and permission limits.

Historical High verification: a tool-free, non-persisted synthetic AIAgent conversation started
on the real unavailable Sonnet endpoint and used the real configured fallback
chain. It reported fallback_activated=true, effective model
`ag/gemini-3.8-flash-high`, and response `FALLBACK_OK` in 3.6 seconds. This verified
actual native model switching, not merely direct access to Gemini. No WhatsApp
test message was sent. `npm test` passed after the provisioning change.

Historical Low-fallback verification: after the owner's earlier change from High to Low, both live
profiles select `ag/gemini-3.8-flash-low`. The same tool-free native fallback
probe activated Low and returned `FALLBACK_OK` in 3.4 seconds. This single short
probe is not an all-account benchmark or proof that a long multi-tool WhatsApp
turn will finish in 3.4 seconds. No automatic default-model change was made;
Sonnet remains primary. `npm test` passed and WhatsApp was connected after restart.
