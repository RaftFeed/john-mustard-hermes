# OpenAI model choices through 9Router

The owner requested the newly connected OpenAI account's models on 2026-11-11
WIB. The authenticated central gateway (`https://ai.raftfeed.dev/v1/models`)
exposes 20 chat model IDs under the `cx/` prefix. The laptop's independent
loopback gateway does not expose this account.

OpenCode on the laptop uses the existing `raftfeedAI` provider. Its 20 added
entries retain the gateway's vision/reasoning capabilities and context/output
limits. Existing providers, credentials and the default model are preserved.
Configuration reload and model discovery both succeeded. A real tool-free
`cx/gpt-6.1-sol` request returned the requested marker (HTTP 200, 2.612 seconds);
this is a single connectivity check, not an all-model benchmark.

The VPS configuration task uses the existing OpenCode runtime worker in a
separate user service. It adds the same models to the existing VPS `9router`
provider and native John model aliases in both profiles. Alias credentials use
`key_env: OPENAI_API_KEY`, never inline keys. The active model, fallback chain,
delegation, permissions and conversation state must be preserved.

Examples of exact model IDs are `cx/gpt-6.1-sol`, `cx/gpt-6.1-terra`, and
`cx/gpt-6-astra`; longer-context and review variants remain separate catalog IDs.
Do not derive these IDs or their limits from model names. New account additions
require checking the authenticated gateway catalog again.

These are additions to installed private configuration, not a change to
`model_tiers.json` or the default policy used by fresh provisioning. Private
configuration backups and worker evidence remain outside Git. No WhatsApp
test message is sent by this task.

Final verified readback: VPS OpenCode and both John profiles now contain all 20 cx choices. Independent comparison with private backups confirms every non-alias configuration value is unchanged. John remains active with Flash Medium defaults; no restart or WhatsApp message was performed. Native selection through a real incoming chat remains untested. The successful OpenCode worker used explicit build mode and cx/gpt-6.1-sol. Earlier Flash High workers spent their budgets exploring source and hit systemd runtime limits; agent misselection was ruled out using stored session metadata.
