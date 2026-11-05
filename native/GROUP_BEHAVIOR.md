# Native group behavior repair — 2026-11-04

Read-only review of the recent group session confirmed replies to ordinary
emoji/stickers and messages without bot mentions/replies. Generated responses
also contained generic closing questions prohibited by the prior John persona.
The migration omitted explicit mention gating and carried an overly generic SOUL.

Changes applied to the live default native profile through the upstream config
setter: `whatsapp.require_mention=true`, `whatsapp.free_response_chats=[]`,
`whatsapp.mention_patterns=[]`. The provisioner now retains these settings.
The actual restarted bridge process had `WHATSAPP_REQUIRE_MENTION=true` and
`WHATSAPP_MENTION_PATTERNS=[]`, with no free-response chat environment value.
WhatsApp health remained connected after restart. No history or personal data
was removed, and no WhatsApp test message was sent.

SOUL in both native profiles restores concise, familiar John replies, respectful
family-group tone, correct current-speaker addressing, DM-owner Lord/Mas usage,
WhatsApp formatting, and no unsolicited closing help questions. It preserves
current native tool names and factual model reporting instead of copying obsolete
legacy tool instructions or the old hardcoded model identity. Prior live SOUL
files were backed up privately before replacement.

Verification:

- Four tests of the actual pinned `WhatsAppBehaviorMixin._should_process_message`
  passed: ordinary text/sticker/emoji/name-only messages rejected; bot phone/LID
  mention accepted; reply to bot accepted; reply to another member rejected;
  DM intake remains independent. Upstream explicit slash-command handling remains.
- Native model probe with the family/Mami scenario returned one short relevant
  joke addressing Mami, without a help offer or follow-up question. This was a
  local CLI conversation, not an outgoing WhatsApp test.
- `npm test` initially had one fixture HTTP failure in the unrelated batch-task
  case; that case passed in isolation. Full `npm test` rerun passed: 301 Node
  cases, module checks, runner tests and 11 bridge tests. No test was weakened.

Persona output is probabilistic; the transport predicate is the enforcement for
ordinary group silence. A future actual tagged/replied group turn should be
checked for tone using its authenticated sender and current message context.
