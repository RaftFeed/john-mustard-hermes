# Reliable briefing, reminders and responsive chat

Agreed 2026-11-13 WIB from the screenshot and scope clarification.

- Fix daily 07:00 WIB briefing and all reminder deliveries automatically.
- Keep exactly one WhatsApp connector: default enabled, owner disabled.
- Reuse that connector for outbound owner jobs, authorized against the current
  owner identity and exact primary profile route. Other chats retain their scope.
- Address long diagnostic conversations and unnecessary restart permission loops.
  Use a bounded eight-turn conversation budget. Per owner correction on
  2026-11-13, self-updates use native Hermes tools by default; the existing
  OpenCode workflow is optional. Keep the selected Flash High model.
- Inform the owner before a necessary restart; execute an already-authorized fix
  through the official deployment path after active work drains.
- Never replay old/unknown reminder deliveries or send unsolicited test messages.
- Verify regression tests, npm test, official deployment and connected health.
  Distinguish accepted transport receipts from actual WhatsApp receipt.

Live scheduled receipt remains an acceptance step after activation. The eight-turn
budget bounds iterations, not total response latency across provider/tool calls.
