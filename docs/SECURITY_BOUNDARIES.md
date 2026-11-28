# User and group boundaries

- Only an exact configured owner account in a DM may change global skills, contacts, digest settings, server operations or external MCP connections. Feature requests remain available to everyone who can chat with John.
- WhatsApp display names are labels, never identity. Caller profiles use exact phone/account lookup. Existing LID mappings predating verified provenance fail closed until WhatsApp supplies authoritative phone metadata again. No suffix or substring identity matching is permitted.
- The queue stays FIFO per chat. Only consecutive plain text from the same sender can coalesce or steer that sender's active turn. Photos, documents, voice calls and fast commands remain separate messages.
- Each group has its own history, notes, tasks and reminders. Group notes never write into the sender's DM memory. Private user data and global owner prompt/skills are not injected into group prompts.
- Incoming group files are archived under the full group JID in SQLite and a separate hashed scope directory on disk. UUID filenames avoid collisions. Private vault commands remain disabled in groups; group archives are not exposed in DM vault listings, and file grants cannot bridge group scopes. Existing files are preserved at their recorded paths.
- External MCP means an additional service connection configured in the dashboard. These connections are included only for a verified owner DM turn; groups and other users retain native search, chat, scoped notes/tasks/reminders and feature requests.

Regression coverage: `tests/security-boundaries.test.js`. The older LID fixture in `tests/llm.test.js` now supplies authoritative `participantPn`; its existing mapping and speaker assertions are retained.
