# Owner dashboard implementation

Build the complete local dashboard requested by the owner, using the existing
HTTP server and Storage methods, with a static browser client and no npm packages.

1. Owner login with password from environment, expiring HttpOnly session, CSRF,
   origin validation, login throttling, and disabled-by-default startup.
2. Data service for overview, scopes, to-do, agenda/reminders, notes, vault metadata,
   contacts, skills/proposals/versions, prompt drafts/history/rollback, MCP config
   and connection probes, activity, and configuration audit.
3. Route every mutation through validation, explicit ownership scope, existing
   storage operations where available, and an audit event. Never expose arbitrary
   SQL, paths, commands, API keys, or unredacted environment values.
4. Persist prompt/MCP revisions in additive SQLite tables. Apply prompt overrides
   at the next turn. External MCP configuration is passed to isolated Hermes workers;
   retain the mandatory John tools and do not permit configuration to impersonate them.
5. Implement responsive navigation, search/filter, readable tables, inline editors,
   validation/error/empty/loading states, destructive confirmations, version history,
   and manual refresh plus non-disruptive polling on monitoring screens.
6. Run API/security/regression tests, full npm test, and bounded desktop/mobile
   browser verification with isolated sample data. Commit and push the migration branch.

Production deployment and real WhatsApp credentials are outside this local build.

Implementation complete. Local validation passed: 170 Node tests, module and runner
self-tests, 4 Python bridge tests, native Hermes smoke, Compose configuration, and
desktop browser flows. Responsive CSS implemented; a mobile viewport was not
available for visual verification. Live provider/MCP credentials and production
WhatsApp/container deployment remain separate from this isolated build.
