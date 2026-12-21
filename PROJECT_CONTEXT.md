# John Mustard Hermes

Canonical project snapshot. Read with `AGENTS.md`, `docs/AI_RULES.md` and
`FEATURES.md`. Git history retains older checkpoints. Historical deployment
results below are not a current live-state check.

## Locked Decisions (Do Not Revert)

- Production runs in `native/`: Hermes gateway, John plugins, native cron,
  `john_hour` and a separate read-only Personal WA sidecar. Legacy `src/`
  behavior is not the specification for the native runtime.
- Zero npm dependencies; Node.js 22+ built-ins only (ADR 001).
- Frozen files require explicit owner authorization: `PERSONALITY.md`,
  `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, `quick_lists.py`.
  `frozen.py` and workflow verification enforce this boundary.
- Todo alerts use `⏰ _[H-1 DEADLINE]_` / `⏰ _[⚠️DEADLINE⚠️]_`, `🔔 *<title>*`,
  then `Senin, DD-MM-YYYY • HH.MM WIB` and optional description in tree branches.
  Neither alert includes a TERLEWAT line. Quick lists retain their overdue badge.
  Never restore legacy deadline headers, `#tugas` or `#done` footers.
- Agenda: `⏰ H-1 Jam kegiatan!` for H-1/exact one-hour early;
  `⏰ _Waktunya jadwal kegiatan!_` for day-of/custom early.
- Quick lists: `_1._`, `Hari ini`/`Besok`/`H-N` (never `Lusa`),
  🔴/🟡/🟢/⚪, `[TERLEWAT]`; no tags or assignees.
  External group source is the final branch `└── _#<group>_`.
  Formatting requests must preserve stored content and URLs.
- Normal WhatsApp lists and briefing cards keep ✅ `[SELESAI]` until
  the deadline passes. Undated tasks leave on completion. Unfinished overdue
  tasks remain visible. Past events drop out after their start, recurring
  events show their next WIB occurrence. These filters preserve IDs and
  history. Use `include_done=true` or `include_completed=true` for history.
- Chat default and native video use `ag/gemini-helium-medium`.
  Auxiliary vision/approval use `cx/gpt-6-luna`; Gemini video failure falls
  back to storyboard and optional Whisper.
- WhatsApp persona: always `Lord Rafid`, never `Mas`; no em/en dashes.
  Mami/Papi and family groups use polite aku/kamu without brainrot.
  Rafid/Karimah/Razita DM and named friend groups use natural satirical WA tone.
- Exactly one WhatsApp ingress, one business writer, one scheduler. Default
  profile owns transport; owner transport stays disabled. Scheduled owner
  sends use scoped outbound-only primary-bridge delivery.
- Host tools are owner-DM only. Owner group messages retain group privileges.
  Authenticated transport and verified bidirectional phone/LID mappings own
  identity; display names, mentions and quoted authors grant no permissions.
- John self-updates from WhatsApp require one original owner DM approval
  before push: `acc <task_id> <sha12>` on a plan whose scope passed pre-flight
  (covers a verified candidate touching only planned files, owner request
  2026-12-21), otherwise `setujui <task_id> <sha12>` per tested candidate. OpenCode edits a disposable checkout.
  Only the supervisor publishes. Actions owns routine activation. Never
  enable unrestricted DMs to repair an open-group startup failure.
- DMs have private business scope; each admitted group has shared group scope.
  Restricted callers receive no generic cron or host capability.
- Native cron owns reminders, independent mandatory event H-1 alerts,
  briefings, Sheets retry, heartbeat and reflection. No second scheduler.
- Claim before sending. Unknown outcomes require reconciliation, never replay.
  Alert claims remain beyond alert eligibility before pruning; generic time-slot
  claims can expire after two days. Pushed/deployed/transport-confirmed and
  phone-received are distinct states.
- SQLite/Vault own business data; Sheets is a one-way monitoring copy.
  Keep WAL, parameterized SQL, defensive migrations and private evidence.
  Shared Markdown/state writes use locks and atomic replacement.
- Markdown owns Layer 3 memory. `.memory_index.sqlite` is a private disposable
  FTS5 cache, never committed or authoritative. Cache errors fall back to scoped
  file recall; busy/locked databases are never deleted as corruption.
- Dashboard memory edits are owner-authenticated, existing-note-only, limited
  to six editable folders and 50,000 UTF-8 bytes, with required SHA-256 revision.
  Chat/tool logs, oversized and frozen files remain read-only. Render Markdown
  through text nodes; retain CSRF/origin/CSP protections and conflict drafts.
- Temporal `superseded`/`archived` notes stay out of active recall and Monday
  review delivery. Regeneration preserves owner-edited temporal metadata.
- Owner people/facts/world/episodes/evolution/WA summaries never enter group
  or non-owner context. Group notes and daily summaries stay chat-scoped.
- Enabled owner stateful learning runs nightly from indexed user evidence;
  pre-dispatch only captures contextual URLs. Non-owner preferences stay scoped.
  Automatic suggestions stage for owner review; never alter/promote frozen core.
- Personal WA #1 is read-only. Non-whitelist message bodies are discarded in
  RAM; only directory metadata may persist before whitelisting. Credentials
  and private runtime data stay out of Git.
- Use the official external deployer with isolated tests, foreground-idle
  checks, import/preflight checks, health checks and rollback. Never replace
  code links/plugins/ledgers through ad-hoc copy/restart sequences.
- Tests never use live `HERMES_HOME`, business paths or credentials. Preserve
  existing test assertions; do not weaken them to accommodate a change.

## Current Runtime and Code Map

- `native/plugins/john/`: identity/store, business tools, media, persona,
  inbound hooks, delivery, heartbeat/reflection/learning/evolution.
- `john_hour`: daily context resets at 00:00 WIB with 30-minute midnight
  grace, maximum 40 active turns. Archives/business records remain.
- `group_context.py`: passive admitted-group observation, 40-message/4,800-char
  buffer and daily logs. Human messages queue during active group turns.
- Group replies require bot mention, reply to bot, or word `john`. Previous
  hybrid classifier/vocative-only policies are superseded. Exact list requests
  run without an LLM; quoted list mappings work only in their original chat.
- `native/personal_wa/listener.mjs`: separate `john-personal-wa` service,
  loopback GET-only control API, `personal_wa.db` separate from `bot.db`.
- `personal_wa_triage.py`: zero-tool extractor, deterministic Policy Gate,
  injection/source checks, dedup, rate limits, confirmation queue and undo.
  Manual `confirmed` is distinct from auto `applied`.
- `personal_wa_media.py`: whitelist image cache <=5 MB/image, seven days/
  150 MiB total. Keyword/captionless images enter background OCR; casual-caption
  images wait for owner `read_media`. PDFs remain selective; reject path escapes.
- `knowledge/`: persistent selective Markdown memory; context budget 12,000
  characters including labels. Owner corrections get 600 characters before
  ordinary context. Topic hints retain ten words and support -nya/-ku/-mu.
  FTS5/BM25 ranks matching notes and retained daily summaries on demand;
  inspect at most 14 daily files per directory. No-hints continuity remains
  latest two. Cross-chat archives require owner episode privileges. Each recall
  turn refreshes once; mtime/size changes capture manual Markdown edits.
- `john_memory`: owner-DM-only search/peek/reindex/lint, no business DB needed.
  Query tokens are quoted; paths reject traversal, hidden components and links.
  The cache uses WAL/private modes and constrained corruption recovery.
  Frontmatter is flat data; lint checks links, duplicates, oversized bullets and
  status. Reflection/weekly review attach bounded, nonfatal lint telemetry.
- Nightly reflection defaults to 23:50 WIB, silent. Daily summaries retain
  14 days, weekly reviews eight weeks, raw WA messages/media seven days,
  and `chat_daily_log` two days. Naive state timestamps mean UTC, budgets retain
  newest turns. Generated SQLite mirrors refresh only when saved hashes still
  match; manual or unknown existing files stay intact.
- Open commitments are never evicted by closed history. Stale (>7-day) work
  remains actionable; automatic capture requires an explicit work deliverable.
  Nightly closure requires matching, explicit completed-work evidence from a
  cited owner user turn; summaries, assistant turns and future plans cannot close.
  Weekly review stages skill/core suggestions, scoped done inventory (no invented
  completion dates) and WA calibration. Rejection/undo evidence decays weekly;
  lifetime counters remain intact. Early-Monday reflection belongs to Sunday.
- Ordinary heartbeat source default: `0 8,11,14,17,20 * * *`, quiet 21:00-08:00
  WIB. Prior live config selected `*/30 8-20 * * *`; current schedule needs
  readback. Sent signals have fingerprint cooldown; suppressed signals have
  a separate two-hour evaluation cooldown. Generic triage timeout is 45 seconds.
  Ordinary nudges defer for 10 minutes after owner-profile WhatsApp activity;
  urgent alerts and Monday reviews bypass this. Repeated task/commitment/hygiene
  fingerprints use capped exponential backoff; operational cooldowns stay fixed.
- Urgent companion: `john.heartbeat.urgent`, `*/5 7-20 * * *` WIB, no-agent/
  local delivery. Configure/pause manages both jobs; existing authorized ticks
  install a missing companion. A manually disabled companion stays disabled
  until configure. Fast-path retains 120-second debounce and filters urgent
  rows before LIMIT30; urgent OCR is capped at two media items/tick.
- WA alerts cover 14 hours. Deterministic delivery sends one complete alert
  per tick, marks only that ID sent and claims by alert ID. New IDs can send
  within the same 30-minute slot; uncertain IDs never replay while eligible.
- Monday ordinary heartbeat delivers the previous Sunday's ISO-week review
  deterministically using a separate weekly claim. An uncertain weekly send
  never replays or blocks unrelated fresh notices. Urgent ticks exclude reviews.
- Daily briefing defaults to 07:00 WIB, two bubbles (todos then events).
  Authorized whitelisted DMs have scoped schedules; empty scopes stay silent.
  Both profiles use `cron.wrap_response=false`.
- Owner native execution uses 96 steps, disabled delegation toolset and
  `agent.auto_recovery_cycles=0`. John code requests use `john_workflow`.
  The direct DM commands are `perbaiki john`, `update john`, `revisi`, `batal`
  and `setujui <task_id> <sha12>`. Approval is bound to task, owner, candidate,
  baseline and steering, expires after 24 hours and cannot be replayed.
  The editor uses Bubblewrap with a temporary home, read-only Git metadata
  and host networking for 9Router. Candidate tests run offline. General
  owner terminal access is unchanged. See `native/WORKFLOW.md`.
- `john_runtime inspect`: bounded/read-only owner diagnostics. Active release
  is `source_revision`; business workspace Git HEAD is a different fact.
- Dashboard: `native/scripts/john_dashboard.mjs`, `dashboard/`,
  `src/dashboard/`, `src/db.js`; loopback 4600 behind authentication. Prompt
  view is read-only. Topbar hosts `Perbarui` and last-updated timestamp, hiding
  empty filterbars on views without filters. Knowledge > Graf Memori offers
  bounded Canvas graph (`fit()`, legible labels, folder clusters), FTS search,
  backlinks, safe reader/editor, full owner CRUD (`create`, `save`, `supersede`,
  `restore`, `delete`), business sync (`people/`, `facts/`, `group_notes/`,
  `vault/`), `preferences/` visibility in graph, `Split`/`Fokus Graf`/`Fokus Baca`
  modes, and automatic `memory_sync` after dashboard mutations to notes,
  contacts, or vault. Preferences stay outside FTS while visible in graph and
  backlinks. No retired hybrid modules.
- WhatsApp notes/save-delete, contacts/save and vault/save sync existing knowledge
  nonfatally. Only hash-matching generated note mirrors may be removed on delete;
  manual edits stay protected. Owner SQLite communication preference owns a
  managed block in `preferences/rafid_comm.md`; persona removes duplicate context.
- Owner distillation includes current personal WA highlights/open commitments/
  scoped done-todo count. Weekly review stages up to five safe candidate pairs
  from 20 active facts for owner confirmation, never auto-superseding facts.
- Sheets uses actual message-send WIB time and original chatlog. Finance
  retains category/nominal; private photo evidence uses per-user folders.
  No invented times/evidence links or public sharing.
- Independent Firecrawl workspace stays separate: `native/firecrawl-ui/`,
  workspace loopback3102/engine3002, owner Cloudflare Access, persistent activity.

## Verification and Release Workflow

1. Record branch/status/staged changes/remotes; preserve unrelated work.
2. Before behavior/output changes run `git log -n 5 -p -- <file>`; read callers.
3. Run `npm test` (`node --test tests/*.test.js`) and affected Python modules.
   This npm script no longer runs deleted runner/legacy bridge suites.
4. Full Hermes integration uses the pinned source/dependency interpreter and
   `python native/scripts/test_runtime.py --source <pinned-Hermes-source>`.
   It creates a disposable profile and strips service settings. Upstream pin:
   `native/upstream.lock.json`, `4e724ccad491be155fb7cbb8e64eaaee059bf80d`.
5. Review diff/callers, whitespace and frozen-file boundaries. Reconcile this
   snapshot; stage task-owned paths only; commit and push directly to `main`
   unless the owner explicitly requests a separate branch.
6. Pushes to main trigger CI and the forced-command native receiver/deployer.
   Check Actions/ledgers/health before claiming deployment. Receipt is separate.
   Already installed+active dashboard shares the tested release, with tracked
   unit refresh, asset verification and unit/link rollback on failure; absent
   or inactive dashboard stays untouched. Pruning protects its fallback release.

References: `native/SECRETARY_FLOW.md`, `native/PER_MESSAGE_CONTEXT.md`,
`native/OWNER_ROUTING.md`, `native/WORKFLOW.md`, `native/MANUAL_DEPLOY.md`,
`native/HOST_MIGRATION.md`, `native/MERGE_AUDIT.md`, `native/FIRECRAWL.md`,
`docs/plans/personal-wa-source-of-truth-spec.md`.

## Recent Checkpoints

- **2026-12-21, Plan-first jobs and pre-flight scope.** `john_workflow plan`
  stores a Markdown plan and exact file list in `awaiting_plan` (not a queue
  barrier). `workflow_scope.py` is the single allowlist for the push gate and
  the pre-flight check. DM `acc <task_id> <sha12>` approves once, then the job
  runs to the end; an in-scope verified candidate skips `setujui`. Skill
  `john-self-update` now holds intake, plan template and run-to-end rules.
  Same night John pushed four commits straight to `main` outside the workflow
  (`2f98375` Codex/agy engines, `8c54ece` bwrap symlink, `2c2483c` deploy
  notice, `788e530` `approvals.mode: off`). Current state: default worker engine
  Codex `gpt-6.3-astra` medium (agy `gemini-helium-high` selectable), official
  CLI auth mounted read-only in the sandbox, owner `approvals.mode` is `off`.
  This supersedes the OpenCode `cx/gpt-6-luna` note below for the default.
  Verification: `npm test` 42 passed, 1 skipped. Full native suite 788 passed
  on the VPS in a disposable checkout (pinned Hermes, Node 22.23.3). Live
  WhatsApp behavior and the next real plan job are unverified. Run Python tests
  locally with `PYTHONUTF8=1` on Windows.

- **2026-12-20, Helium Medium for chat and video.** Fresh provisioning reads
  `native/model_tiers.json`. Deployment applies `default_model.py` before
  `media_models.py` for both profiles. Delegated workers retain Flash High.
  Node tests passed 42 with one runtime-only skip. All 49 targeted native
  tests passed on the VPS in an isolated checkout with Node 22.23.3.
  The full native gate and activation run after push.

- **2026-12-19, Owner-approved self-updates and gateway recovery.** See
  `.plans/john-self-update-spec.md`. A simulated worker patch went through
  pinned Kanban, offline tests, one approval, the real hook, a disposable
  local Git remote and simulated health readback. Both OpenCode attempt
  slots use `9router/cx/gpt-6-luna` intentionally. It edited a disposable
  file through the actual VPS sandbox. The earlier models failed despite
  appearing in the catalog. The chat model and two-attempt cap are unchanged.
  Actions #86 and #87 each passed 742 VPS tests. Gateway startup refused
  open groups without explicit opt-in. Rollback left the service inactive
  with both release records and code pointing at `3830112`. The owner wants
  open groups and restricted DMs. Never silently change that policy.
  Default-profile WhatsApp preflight blocks an invalid open-group rollout
  before switching releases. It accepts international numbers with a leading
  plus. Pinned bridge fixtures accepted a new group and listed DM and rejected
  an unlisted DM. After owner approval the default profile received only the
  WhatsApp-specific opt-in. Recovery on `3830112` passed three consecutive
  health checks. One bot bridge reported open groups and the unchanged DM
  allowlist. Isolated admission/workflow checks on the VPS passed 53 tests.
  Verify the subsequent release separately. Phone receipt untested.
  Local npm 41 passed, 1 skipped. Windows CI selection 275 passed, 27 skipped.
  Linux with pinned Hermes passed 110 targeted tests and the 60-test
  workflow/model selection after changing the OpenCode route.

- **2026-12-19, Owner DM alert context:** Shared delivery captures Hermes'
  final notification text and mirrors confirmed sends after restoring owner
  scope. Native John todo, reminder and agenda scripts use the same context.
  On mirror failure the next authenticated DM can use up to four messages
  once within 30 minutes and the same WIB day. Quotes and resets discard
  pending references. Context failures never trigger delivery retries.
  The first VPS gate exposed mismatched test clocks after plugin discovery.
  The fixture now reinstalls all four hooks and restores them after each test.
  Pinned Hermes with simulated transport, 250 local Python tests passed. npm
  41 passed, 1 skipped. Live WhatsApp and model behavior unverified.
  See `.plans/owner-dm-alert-spec.md`.

- **2026-12-13, Dashboard Skeleton & Interactivity Polish:** added page-aware monochrome skeleton shimmer (`renderSkeleton` for overview, runtime/prompt, tables, and split pane), 1-click hover split button on sidebar items, clickable overview summary links, inline to-do check toggles with quiet background reload, click-row-to-edit (`todos`, `agenda`, `contacts`, `skills`), `/` search & `Escape` close shortcuts, and slide/scale motion with `prefers-reduced-motion` support (`dashboard/app.js`, `dashboard/style.css`). Verified via `node --check dashboard/app.js` and `npm test` (40 pass, 1 skip).

- **2026-12-13, Hermes v1.0 Usability Overhaul Phase 2 (Local Windows Machine Bridge):** added `native/local_machine/bridge_daemon.py` (loopback `127.0.0.1`, Bearer token auth, directory whitelist rejecting traversal/symlinks, default `ask-every-time` approval queue with 10-min TTL, per-session `read_only_auto` toggle that never auto-approves `write_file`/`run_command`), `native/local_machine/start_tunnel.ps1` + `README.md`, owner-DM-only `john_local_machine` plugin tool (`native/plugins/john/local_machine.py`, `schemas.py`, `tools.py`, `plugin.yaml`), and Dashboard **Pengaturan → Mesin Lokal** approval/policy UI (`/dashboard/api/local-machine`). Local verification: `npm test` 40 pass/1 runtime-only skip (41 total); isolated Python 5-module suite (`test_local_machine.py`, `test_backup.py`, `test_dashboard_memory.py`, `test_frozen_files.py`, `test_plugin_manifests.py`): 35 passed. Frozen files and `package.json` unchanged.
