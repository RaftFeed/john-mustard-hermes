# John on native Hermes Gateway

Status: proposed for written review; production has not been migrated.

## Agreed outcome

John is a personal assistant and coding assistant running on native Hermes. The owner selected native Hermes plus plugins/skills for John-specific features. Preserve personal tasks with deadlines, logbooks, evidence, and Sheets synchronization. Replace our JavaScript agent orchestration rather than disguising it as a skill.

## Runtime boundary

Use upstream Hermes Gateway for inbound messages, agent sessions, tool dispatch, outgoing messages, model fallback, and native media handling. Its official WhatsApp transport uses Node.js/Baileys; native Hermes does not mean eliminating upstream JavaScript. No custom John proxy, model callback, or parallel agent loop remains in the final message path.

Use native terminal/files/browser/delegation, memory/session search, skill management, cron, vision and the opt-in video toolset. Configure and verify native STT for voice notes and an appropriate vision-capable model/provider. Existing provider infrastructure such as 9Router may remain an external endpoint, without becoming a second agent orchestrator. Do not equate session todo_list with personal tasks.

## John extension

Implement a Python plugin through the documented Hermes plugin API. It owns only business operations: persistent personal tasks/deadlines, logbooks/evidence, and Sheets sync. Use skills for workflow instructions, including skill-factory where compatible. Skills must not contain credentials or substitute prose for executable persistence.

Preserve existing SQLite schema and WAL, prepared statements, vault files, logbook identifiers and sync retry state. Establish the exact Python read/write mapping against src/db.js before implementation. Do not silently copy chat history into Hermes state.db or treat bounded MEMORY.md as a database migration target. Only one production writer and one reminder/sync scheduler may operate at a time.

The owner approved retiring the legacy # command layer after native contract testing. Integrate John business operations directly as Hermes plugin tools, callable through ordinary conversation; use native slash commands only when useful and without an obligatory /john wrapper. Replace overlapping generic commands with upstream built-ins. Do not patch upstream core or retain a JS proxy merely to preserve the old prefix.

## Security boundary

Keep execution non-root and sandboxed. Resolve owner identity from transport-authenticated sender metadata, not message text. Group sessions must not receive owner terminal access, credentials, personal records, memory, or private media. A sender allowlist alone does not prove tool or memory isolation.

Before cutover, verify upstream per-chat routing, profile/session memory boundaries, tool policy and approval behavior against the pinned source. If one WhatsApp identity cannot safely serve owner and groups with native isolation, keep group migration blocked and present the verified native alternative. Do not weaken isolation to meet the one-runtime goal. Never run two gateways with the same WhatsApp credentials concurrently.

## Migration and rollback

1. Inventory and pin a single supported upstream revision, including official bridge and plugins. The existing host gateway and Docker bridge use different revisions. Identify all callers of the host gateway before changing it.
2. Back up config, credentials, SQLite using a consistent backup, vault and schedules. Record service/network dependencies and restoration commands. Do not commit private backups.
3. Build an isolated native candidate with no production message delivery. Port and test the John plugin using a database copy. Validate auth-session compatibility offline where possible; do not promise QR-free migration.
4. Test native text, image, quoted image, voice note, video and quoted video. Check missing/expired/unsupported media and provider failure produce honest errors. Verify owner coding tools, delegation and skill creation, persistent tasks/deadlines, logbook export, failed Sheets retries, deterministic commands, and group denial/isolation.
5. Stop the old consumer and schedulers, take a final consistent backup, switch one production consumer to native Hermes, and check owner delivery and logs. Preserve a documented rollback to the old pinned runtime and data. No unrequested messages to other people for testing.
6. Disable obsolete John bot, custom hermes-chat callback bridge, patched WhatsApp proxy, scheduler and dashboard tunnel only after their replacements and dependencies are verified. Keep unrelated workloads and provider infrastructure. Remove obsolete source after successful acceptance; do not merely leave a selectable legacy engine.

## Acceptance

Exactly one active consumer per WhatsApp account. Ordinary owner chat needs no hermes/vps keyword. Upstream owns the agent loop and generic tools. John plugins preserve persisted business data; legacy # commands are retired as approved. Native media works end to end or reports the actual limitation. Owner/group isolation is demonstrated with negative tests. Existing npm test stays green throughout transition; add meaningful plugin and migration checks without weakening existing tests. Update AI_RULES.md and FEATURES.md to reflect the accepted architecture when implementation changes those contracts.

## Official references

- https://hermes-agent.nousresearch.com/docs/user-guide/messaging/whatsapp
- https://hermes-agent.nousresearch.com/docs/reference/tools-reference
- https://hermes-agent.nousresearch.com/docs/user-guide/features/plugins
- https://hermes-agent.nousresearch.com/docs/user-guide/features/cron
- https://hermes-agent.nousresearch.com/docs/user-guide/features/tts
- https://hermes-agent.nousresearch.com/docs/user-guide/features/memory
- https://hermes-agent.nousresearch.com/docs/user-guide/security

## Review gates still open

The owner approved the written spec and selected inline plan execution. Contract probes verified profile routing, credential/tool lookup scoping, and the fail-open # incompatibility; the owner then approved direct native integration and retirement of obsolete commands. OS sandbox and end-to-end owner/group isolation remain acceptance checks. This document authorizes no destructive data conversion.
