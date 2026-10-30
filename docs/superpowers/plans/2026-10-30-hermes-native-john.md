# Native Hermes John Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace John's custom JavaScript agent runtime with upstream Hermes Gateway while preserving John's persisted personal-assistant features through a native Python plugin.

**Architecture:** One native gateway consumes WhatsApp messages. Native profiles separate owner and group capabilities; the John plugin provides business tools and deterministic commands, with no LLM loop or transport of its own. Stage against copied data before a controlled single-consumer cutover.

**Tech Stack:** Pinned upstream Hermes Python runtime and its official Node/Baileys bridge; Python standard-library SQLite/HTTP/ZIP; existing provider endpoints; existing Node regression suite. No new npm dependencies.

## Global Constraints

- Approved spec: `docs/superpowers/specs/2026-10-30-hermes-native-john-design.md`.
- Keep execution non-root and sandboxed.
- Never run two gateways with the same WhatsApp credentials concurrently.
- Preserve existing SQLite schema and WAL, prepared statements, vault files, logbook identifiers and sync retry state.
- Only one production writer and one reminder/sync scheduler may operate at a time.
- Owner-approved amendment: retire legacy # commands; integrate business operations directly into Hermes plugin tools and use built-in generic commands.
- Group sessions must not receive owner terminal access, credentials, personal records, memory, or private media.
- Existing npm test stays green throughout transition; add meaningful plugin and migration checks without weakening existing tests.
- Preserve unrelated `runner/Dockerfile` edits and untracked user work. Stage exact task-owned paths. Commit and push verified logical changes.
- Do not send test messages to other people. Keep production consumer unchanged until candidate acceptance passes.

## Source findings and design consequences

The current pinned source is `.runtime/upstream/NousResearch-hermes-agent-4e724cc`, revision `4e724ccad491be155fb7cbb8e64eaaee059bf80d`. Check availability and security suitability before making it the native deployment pin; do not silently select latest or update the shared host gateway.

`gateway/profile_routing.py` supports `profile_routes` and conjunctive `chat_id`/`user_id` matching. Route owner by explicit DM chat identity, never by sender alone: a sender-only rule would also grant the owner profile when the owner speaks in a group. Unmatched chats use a restricted default profile. Routing support is established; filesystem, memory and credential isolation still need negative tests.

`hermes_cli/plugins.py` exposes `register_command` for slash commands. `gateway/run_inbound_consumer.py` exposes `post_gateway_admission` with `{action: handled, reply: text}` but deliberately fails open on exceptions/timeouts. That hook alone cannot guarantee the existing # command contract. Task 1 must prove a deterministic, fail-closed native path; do not ship a best-effort hook and call it equivalent.

## File responsibilities

New native code lives under `native/`; avoid modifying the currently serving message path while preparing the candidate.

- `native/upstream.lock.json`: upstream repository and exact revision, bridge revision/source relationship.
- `native/README.md`: local validation, configuration, candidate startup and operational boundaries.
- `native/Dockerfile`, `native/compose.yaml`: reproducible native candidate, persistent profiles, non-root execution and explicit sandbox mounts.
- `native/config/`: public configuration templates only, restricted default profile and owner profile. Private identities/secrets are rendered outside Git.
- `native/plugins/john/plugin.yaml`, `__init__.py`: native registration only.
- `native/plugins/john/identity.py`: authenticated source-to-scope decisions.
- `native/plugins/john/store.py`: existing-schema SQLite operations and transactions.
- `native/plugins/john/tasks.py`, `notes.py`, `vault.py`, `logbook.py`, `sheets.py`: business capabilities, no generic agent/tool framework.
- `native/plugins/john/commands.py`: deterministic command dispatcher.
- `native/plugins/john/tools.py`: tool schemas/handlers with server-resolved caller scope.
- `native/plugins/john/jobs.py`: idempotent business maintenance invoked by native cron.
- `native/tests/`: standard-library unittest tests and upstream integration harnesses.
- `native/scripts/backup.py`, `verify_backup.py`, `preflight.py`: consistent backup, restore validation and fail-closed readiness checks.
- `docs/operations/hermes-native-cutover.md`: concrete service switch and rollback runbook.
- Existing `AI_RULES.md`, `FEATURES.md`, deployment workflow and compose: update only as the implementation changes their contracts.

## Task 1: Prove native extension and isolation contracts

**Files:** Create `native/upstream.lock.json`, `native/README.md`, `native/tests/test_upstream_contracts.py`, `native/tests/test_native_routing.py`, `native/tests/test_fast_command_gateway.py`.

**Interfaces:** Tests import the pinned upstream directly from an explicit `HERMES_SOURCE` path. They exercise actual routing, gateway hooks and command dispatch; do not replace those with a fake reimplementation. No production adapter credentials are supplied.

- [ ] Record exact source revision, Python/Node requirements, host gateway callers and current production Compose services. Keep only sanitized metadata.
- [ ] Add routing tests for owner DM, owner message in group, another user's DM, unknown LID and missing routed profile. Confirm group never selects owner profile. Use these illustrative fixtures, not private production IDs:

```python
from gateway.profile_routing import ProfileRoute

def test_owner_dm_route_does_not_match_group():
    route = ProfileRoute(name="owner-dm", platform="whatsapp",
                         profile="john-owner", chat_id="10001@s.whatsapp.net")
    assert route.matches("whatsapp", chat_id="10001@s.whatsapp.net")
    assert not route.matches("whatsapp", chat_id="20001@g.us", user_id="10001")
```

- [ ] Add real gateway tests with a provider spy: `#ping`, unknown `#command`, command storage exception, callback timeout, busy session, duplicate message and concurrent commands must make zero provider calls. Also assert exactly one response and no duplicate mutation. First demonstrate the raw post-admission hook's timeout fallback, then investigate the pre-dispatch/native command path.
- [ ] Establish a native fail-closed # solution using documented hooks/command registration without patching upstream core. If unavailable, stop this task and present the exact incompatibility plus choices: native slash migration or a narrowly scoped upstream extension. Do not retain the JS orchestrator as a hidden fallback.
- [ ] Test separate profiles with sentinel owner memory, owner vault and owner-only tool registration. Exercise actual gateway profile scope and tool dispatch, including cron and delegation; group access must be denied. Profiles alone are not OS isolation: verify sandbox mounts and environment too.
- [ ] Run `python -m unittest discover -s native/tests -v` in the pinned Hermes environment, then `npm test`. Commit only after tests establish the required contract. Update the lock with the verified revision.

## Task 2: Preserve persisted business data

**Files:** Create `native/plugins/john/store.py`, `identity.py`, `native/scripts/backup.py`, `verify_backup.py`, `native/tests/test_store_compatibility.py`, `test_identity.py`.

**Interfaces:** `Store(db_path)` owns a SQLite connection; scoped operations take an internally constructed caller scope. Existing `src/db.js` and `src/logbook.js` define schema and behavior; do not introduce renamed replacement tables. `backup.py` uses `sqlite3.Connection.backup`, not a raw copy of a live WAL database.

- [ ] Generate synthetic fixture databases through existing Node Store initialization and logbook initialization. Inspect all existing migrations before selecting a schema version. Compare table/column/index metadata and representative rows before and after Python access.
- [ ] Write failing tests for task deadlines/status, notes, reminders, contacts, settings, LID mappings, vault metadata/permissions and multi-book logbook revisions. Include quoted SQL in titles to prove bound parameters, and account/group isolation.
- [ ] Implement schema-preserving parameterized operations and explicit transactions, preserving WAL and current timestamp formats. Reject unknown/untrusted identity; never infer owner from phone suffix or prompt text.
- [ ] Implement consistent backup plus vault manifest with byte sizes and SHA-256 checksums. Restore to an isolated path and compare integrity, row counts and attachment hashes:

```python
with sqlite3.connect(source_path) as source, sqlite3.connect(backup_path) as target:
    source.backup(target)
    assert target.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
```

- [ ] Run the native tests and `npm test`. Commit the verified data layer and backup utilities, without private fixtures or backups.

## Task 3: Native John tools and deterministic commands

**Files:** Create plugin manifest/registration, `tasks.py`, `notes.py`, `vault.py`, `commands.py`, `tools.py`; create `native/tests/test_plugin_tools.py`, `test_command_parity.py`, `test_scope_denial.py`.

**Interfaces:** Tool handlers obtain caller identity from Hermes execution/session context; schemas must not let the model choose an owner identity. `commands.py` returns structured handled/reply results through the Task 1 verified native path. Business methods commit then reread the affected record before returning success.

- [ ] Inventory every current command in `src/commands.js` and business tool in the existing MCP/tool registry. Record each as native replacement, John plugin operation, or deliberate removal requiring review. Include private notes/vault, contacts and personal reminders; do not silently drop features outside todo/logbook.
- [ ] Write parity tests using existing behavioral fixtures: add/list/complete/update task with deadline, note CRUD/search, reminder CRUD, authorized vault access, deterministic help and unknown-command error. Mutation failure must never return success.
- [ ] Implement only John business operations. Generic terminal/browser/search/media/skills/session management delegate directly to upstream built-ins, with no Node HTTP bridge or outer agent loop.
- [ ] Register plugin tools and the verified # command path. Test actual plugin load/validation and denied direct tool calls from group scope; denial must happen before database or vault access.
- [ ] Run native tests, upstream plugin validation and `npm test`. Commit the plugin with no production consumer change.

## Task 4: Native logbook, evidence and Sheets parity

**Files:** Create `logbook.py`, `sheets.py`, `native/tests/test_logbook.py`, `test_sheets.py`, `test_evidence.py`.

**Interfaces:** Preserve `logbook_books`, `logbook_entries`, active-book setting, per-book spreadsheet IDs and the eight CSV columns from `src/logbook.js`. Native media handling supplies local evidence paths, which are validated and copied into authorized storage before any analysis. Google OAuth credentials remain external.

- [ ] Port current validation tests: valid real calendar dates, HH:MM, end after start, field length limits, required columns and complete-only export. Test multiple books, source-message deduplication and original evidence persistence on analysis failure.
- [ ] Implement plugin business workflow using native vision output as untrusted draft data. Missing metadata remains missing; no inferred timestamps, locations or activity details are silently marked confirmed.
- [ ] Test Sheets with an injected HTTP transport: token refresh, existing/new spreadsheet, configured folder, 429/5xx, expired token and partial failure. Failed sync retains dirty state; successful sync records the correct book/revision. Preserve one-way authoritative local data.
- [ ] Implement Python standard-library HTTP/CSV/archive behavior matching current export and OAuth contracts. Keep credentials and evidence out of logs.
- [ ] Run native tests and `npm test`. Commit verified logbook/sync parity.

## Task 5: Native scheduling, media and skill creation

**Files:** Create `jobs.py`, `native/config/` templates, `native/tests/test_jobs.py`, `test_native_media.py`, `test_skill_workflow.py`; update `native/README.md`.

**Interfaces:** Native cron invokes idempotent John maintenance. Generic reminders may use native cron directly only where persistence/delivery matches existing semantics. Existing stored reminders are not re-created twice. Native skill_manage owns skill creation; skill-factory supplies a compatible workflow, not its own runtime.

- [ ] Test duplicate/concurrent maintenance ticks, restart recovery and failed deliveries with controlled clocks. Use a stable business-item identity and persisted delivery state; document the ambiguous send/ack window rather than claiming exactly-once transport delivery.
- [ ] Configure native vision, opt-in video and STT with available provider capabilities; install only required upstream-supported dependencies. Validate text, photo, quoted photo, VN, video, quoted video, corrupt media, expired cache and provider timeout. Synthetic audio must contain a known sentence and analysis must recover it.
- [ ] Test owner-created skill survives restart and is listed/read by native tools; verify skill-factory compatibility before installing it in the owner profile. Group must not read/write owner skills or delegate to owner tools.
- [ ] Verify native provider fallback separately for main chat, vision and STT; no assumed shared fallback. Test unavailable provider produces an honest bounded error, not a fabricated observation.
- [ ] Run native tests and `npm test`. Commit configuration templates and verified job/media/skill integration without credentials.

## Task 6: Reproducible native candidate and deployment checks

**Files:** Create `native/Dockerfile`, `native/compose.yaml`, `native/scripts/preflight.py`, `native/tests/test_deployment.py`; update `.github/workflows/deploy.yml`, `AI_RULES.md`, `FEATURES.md`.

**Interfaces:** Candidate is opt-in and starts without live WhatsApp credentials. Upstream revision comes from the lock. Secret values and owner identities are rendered into private files outside Git. Preflight exits nonzero on duplicate consumer, missing backup, unsafe mount, wrong revision or failed required tests.

- [ ] Add failing configuration checks for root execution, host-root mount, public dashboard bind, owner vault in group profile, duplicate WhatsApp credentials, shared writable group/owner workspace and absent rollback artifact.
- [ ] Build the pinned native runtime and official unpatched WhatsApp bridge. Keep the shared host gateway untouched until all its callers have an explicit destination. Start candidate against a copy of data with outbound delivery disabled.
- [ ] Exercise real plugin loading, session routing, sandbox tools, profile memory, cron and media through the candidate. Inspect actual process path to show no request traverses `src/llm/engine.js`, `hermes_bridge/server.py` or `whatsapp_bridge/proxy.js`.
- [ ] Extend CI with native tests and candidate build/config validation. Keep existing Node tests while old paths remain. Update architecture contracts to distinguish candidate from production truthfully.
- [ ] Run complete checks and `npm test`; commit/push only task-owned files. Do not let an ordinary candidate-preparation deployment activate a second live consumer.

## Task 7: Controlled cutover and rollback rehearsal

**Files:** Create `docs/operations/hermes-native-cutover.md`; update deployment configuration only after candidate acceptance.

**Interfaces:** The runbook must contain actual inspected service names and absolute VPS paths, not guessed commands. A cutover has one consumer, one data writer and one scheduler. Native gateway health alone is insufficient: owner delivery, media and business persistence must pass.

- [ ] Rehearse restoring the Task 2 backup and booting the old pinned runtime against restored data in isolation. Verify database integrity and evidence hashes.
- [ ] Record actual service start/stop/status commands, current dependencies and backup locations. Check WhatsApp session compatibility against the pinned adapter; arrange pairing only if the existing auth format is incompatible.
- [ ] Stop old consumer/schedulers, drain active turns, create final consistent backup, and transfer final data once. Activate native consumer without simultaneously authenticating the old bridge.
- [ ] Verify owner DM with no keyword, known image/VN/video, deterministic command, task persistence, logbook export and scheduler delivery. No unsolicited external test messages. Check logs for duplicate responses and denied group access.
- [ ] If acceptance fails, stop native writer and restore both the pinned runtime and consistent data snapshot before restarting old consumer. Do not point old code at a database mutated incompatibly by the new plugin.
- [ ] Record actual outcomes and material limitations. Commit/push verified operational configuration and runbook.

## Task 8: Retire obsolete custom engines

**Files:** Modify existing Compose/deploy documentation and architecture contracts; remove obsolete custom agent/bridge/scheduler code only when dependency analysis confirms no active callers. Preserve historical regression evidence.

**Interfaces:** The final active path is official WhatsApp bridge → native Gateway → native agent/tools plus John plugin. No selectable legacy JS agent backend remains. Provider infrastructure and unrelated VPS services are not obsolete merely because they use Node.

- [ ] Trace each service caller, mount and endpoint before disabling old bot, hermes-chat callback bridge, patched WhatsApp proxy, custom scheduler and dashboard tunnel. Keep unrelated workloads and required provider services.
- [ ] Remove custom generic agent engines and callback configuration after native acceptance. For required old tests that import removed files, preserve assertions and behavioral coverage in the native integration suite; do not delete or weaken tests to obtain a green run. If direct retirement conflicts with mandatory historical tests, separate compatibility test fixtures from deployable runtime explicitly.
- [ ] Run `npm test`, all native tests, deployment validation and live owner acceptance. Confirm a process/service inventory shows a single account consumer and no old agent controller.
- [ ] Commit/push exact retirement changes and report retained services with their purpose, final commit hashes, checks and rollback location.

## Review and execution handoff

The plan covers every approved spec section. Task 1 is an explicit stop gate for two unresolved native contracts; implementation must not assume success or silently weaken them. Tasks 2–6 prepare a candidate without replacing production. Task 7 changes production only after acceptance. Task 8 removes obsolete code after successful cutover.

Select execution method after reviewing this written plan: subagent-driven execution with review between tasks, or inline execution with checkpoints. The chosen execution skill controls task execution; this document itself does not record that choice.

### Execution record, 2026-10-30

The owner selected inline execution. Task 1 is in progress; Tasks 2–8 have not
started. Twenty-three pinned-source probes now reproduce routing, missing-profile
denial, routed hook scope, credential/tool lookup isolation and command fallback
on Windows and an isolated Linux runtime. See `native/README.md` for the tested
boundaries and exact reproduction commands.

The Task 1 stop gate was reached: native hook failures allow `#` messages to
reach the agent. A native `/john` command passes the tested missing-handler and
handler-error cases without an agent call. The owner has been asked to choose
native slash commands or a narrowly scoped upstream prefix change. No command
compatibility change, product plugin, live consumer switch or service retirement
has been implemented. OS sandbox, cron/delegation and busy-command acceptance
checks remain open; Task 1 must not be marked complete yet.

The owner subsequently resolved this gate: integrate directly into Hermes and
remove obsolete commands. Retire the # layer rather than preserve it through a
proxy or core patch; no mandatory /john namespace. Tasks 1 and 3 command-parity
requirements are superseded by this amendment. Continue data/plugin work while
retaining the remaining isolation and candidate acceptance gates before cutover.

Candidate data access, backup/verification and real Hermes plugin registration
are implemented. Six business tools now cover tasks, notes, contacts, historical
agenda, vault and logbooks; the native pre-dispatch hook persists owner photo
evidence before analysis. Logbook export and one-way Sheets parity tests pass.
The full native suite has 65 passing tests and upstream plugin validation passes
all mandatory checks. Generic media/provider, scheduling migration, sandbox
acceptance, deployment and production cutover are still outstanding. See
`native/FEATURE_MAP.md`; do not infer completion from the presence of plugin code.
