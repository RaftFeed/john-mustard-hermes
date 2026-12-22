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
  (covers Tier 1 in-plan candidates), otherwise `setujui <task_id> <sha12>` per
  tested candidate. Tier 2 (`tools.py`, `schemas.py`, `store.py`, non-router/
  non-self-update `skills/*`, `native/personal_wa/*`, `native/model_tiers.json`,
  `native/scripts/bridge_resilience.py`, `native/host/HEARTBEAT.md`,
  `native/scripts/pair_*.py`, and explicitly planned existing test
  edits) always needs `setujui`. Gate, workflow, identity, inbound, `wa_hooks.py`,
  other `native/scripts/`, `native/worker_skills/`, `skills/john-self-update/`,
  `skills/john-coding-router/`, CI and frozen files stay closed. Workers run in
  `bwrap` (`codex` default, `agy`/`opencode` supported) with read-only `.git`
  and read-only `native/worker_skills/`. Only the supervisor publishes; Actions
  owns routine activation. Never enable unrestricted DMs to repair open groups.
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
- `email_store.py`, `email_adapters.py`, `email_privacy.py`, `email_triage.py`,
  `native/scripts/pair_email.py`: multi-account read-only Email listener
  (Personal Gmail + Campus IPB `@apps.ipb.ac.id`), Python stdlib only.
  `GmailApiAdapter` (`gmail.readonly` OAuth2, `historyId` delta, `q=` live
  search, `threads.get`) and `ImapAdapter` (`EXAMINE` + `BODY.PEEK[]`,
  `X-GM-RAW "category:primary"`). Isolated `email.db` (WAL, `0o600`, 7-day raw
  purge). `email_privacy.py` blocks/redacts OTP/2FA/password-reset/magic-link
  emails and masks bank/card numbers before storage/LLM/memory. Deterministic
  `.ics` parser (`STATUS:CANCELLED` emits `notify_owner`), selective PDF/image
  (`<=5 MB`) extraction with immediate temp cleanup. Billing/UKT/subscription
  items emit `notify_owner` plus pending confirmation (never silent
  auto-write). `update_todo`/`update_reminder` scoped to owner `chat_id`; event
  reminders use `task_type='acara'`. On-demand `john_email` `search` checks
  local 7-day cache then live read-only fallback (`read_thread` bounded,
  untrusted data). Nightly `knowledge/emails/<account_label>/YYYY-MM-DD.md`
  summaries retain 14 days (owner-DM-only).
- `proactive.py`: High-touch JARVIS Living Agent prompt engine with
  `proactive_prompts` lifecycle (`open`/`answered`/`snoozed`/`dismissed`),
  uncapped check-ins outside `21:00-08:00 WIB` quiet hours (`urgent_bypass_quiet_hours`
  default `false`), 10-min active-chat defer for non-urgent nudges, and `4-6h`
  gentle follow-ups updated in place via `bump_followup()`. Covers pending
  confirmations (WA #1 + Email), overdue/undated/post-event/commitment
  check-ins (`evolution.due_commitments`), cross-source conflicts/missing-link
  gaps, and open-loop DM/memory prompts. Owner-DM-only context injection and
  `john_proactive` tool (`list_open`, `answer`, `snooze`, `dismiss`).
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
  Owner WA #1 briefing footer shows only pending confirmations (`Menunggu
  konfirmasi`), omitting auto-applied lines. Authorized whitelisted DMs have
  scoped schedules; empty scopes stay silent. Both profiles use
  `cron.wrap_response=false`.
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

- **2026-12-22, Option 3 Unified Async Coding Engine (Route A + Route B) &
  core anti-loop hardening (loop-judge approved in 2 rounds).** Fixed 4 Route A
  core bugs: `workflow_sandbox.py` `regression()` now accepts `^(?:FAIL|ERROR):`
  on baseline (rejecting `SyntaxError`/`IndentationError`) so new-feature tests
  work; `workflow_verify.py` enables `safe_local_retry` for sandboxed
  local-commit test failures so attempt 2 self-heals with `revision.md`;
  `workflow_supervisor.py` watchdog refreshes `last_progress` when
  `unique_observations` increments (fixing Codex JSONL no-timestamp false
  stalls); `workflow.py` `summary()` surfaces head-of-line blocked jobs on
  queued rows. Unified Route A (`repo_mode='john_self'`) and Route B
  (`repo_mode='vps_repo'`) inside `john_workflow` with defensive `ALTER TABLE`
  migrations (`repo_mode`, `repo_path`, `repo_key`, `test_cmd`, `engine`),
  fail-closed `workflow_repo.py` boundary validator (allowed VPS roots,
  hard-blocks system/secret/John install roots and any `john-mustard-hermes`
  clone/subdirectory), per-repo serial / cross-repo parallel claiming
  (`max_concurrent_workers=3` in `model_tiers.json`), RO `.git` `bwrap`
  sandboxes (`build_vps_worker_args`, `build_vps_judge_args`,
  `build_vps_test_args`), `settle_vps_job` (no auto-push, never enters
  `take_approval()`/`publish()`), fixed `vps_judge_loop.py` (`--full-auto`,
  `--dangerously-bypass-approvals-and-sandbox` in bwrap judge,
  `PYTHONDONTWRITEBYTECODE=1`), and concise `workflow_notice.py` `vps_repo`
  notices. Added deterministic chat `loop_guard.py` circuit breaker (3x
  identical errors / 4x identical repeats, preserving `agent.max_turns=96`)
  wired in `__init__.py`, and aligned `john-coding-router`,
  `john-delegate-opencode`, and `OPERATIONAL.md`. Spec saved at
  `.plans/john-unified-coding-engine-spec.md`. Frozen files untouched. Verified
  locally: `npm test` 42 pass / 0 fail / 1 skip; 10-module Python workflow
  suite 102 run / OK (1 skip, including `HERMES_HOME == TMPDIR` isolation).
  VPS `test_runtime.py --source <pinned-HERMES_SOURCE>` pending GitHub Actions
  deploy gate.

- **2026-12-22, Workflow owner-DM approve shortcuts, judge notification/stderr
  fix, judge sandbox env & concise notices (loop-judge approved in 1 round).**
  Added case-insensitive single-word owner-DM shortcuts (`gas`/`acc`/`lanjut`/
  `setujui`) in `workflow_dm.py` with full transport-evidence/auth checks,
  requiring exactly 1 active job in matching state (`awaiting_plan` /
  `awaiting_approval`) and rejecting ambiguity/mismatch. Fixed
  `workflow_supervisor.py` so `judge_approved` updates DB state/stage directly
  without emitting a spurious `blocked` notice before `offer()`, added
  `StandardError=append:` `judge-stderr-<attempt>-r<round>.log` capture with
  sanitized excerpts on `judge_exhausted`, and forwarded transition `stage` in
  `tick()`. Guarded `judge_approved` against `blocked`/`judge_exhausted`
  rendering and shortened `workflow_notice.py` templates to 1-2 human lines
  without raw dumps, test counts, boilerplate, or redundant `Job | SHA`
  footers. Updated `workflow_sandbox.py` (`build_judge_args` and
  `build_worker_args`) to mount pinned Python, sibling workspace, and
  `HERMES_SOURCE` read-only with deduplicated `PATH` and
  `PYTHONDONTWRITEBYTECODE=1` (keeping `work` RO for judge, RW with RO `.git`
  for implementer), guarded `python.parents[1]`, and wrote sanitized
  `verify-failure.log` on regression/test failures. Updated
  `workflow_supervisor.py` (`launch()` lists all 12 mounted worker skills plus
  RO `python3`/`HERMES_SOURCE` note; `automatic_settle()` auto-retry writes
  sanitized failure excerpt to `revision.md`). Documented 1-word approve
  shortcuts in `skills/john-self-update/SKILL.md`.
  Added regression tests in `test_workflow_dm.py`, `test_workflow_judge.py`,
  `test_workflow_multi_engine_unit.py`, and `test_workflow_notice_relay.py`.
  Frozen files untouched. Verified locally:
  `npm test` 42 pass / 0 fail / 1 skip; Python workflow suite 77 run / OK
  (1 skip; `test_workflow_codex.py` not run on Windows due to SSH fixture).
  VPS `test_runtime.py --source <pinned-HERMES_SOURCE>` pending GitHub Actions
  deploy gate.

- **2026-12-22, Heartbeat proactive signal dedup & existing-todo reminder
  phrasing fix (loop-judge approved in 1 round).** Deduplicated overlapping
  `proactive_*` signals in `heartbeat.py` (`collect_signals`) against
  `todo_overdue`, `commitment_due`, `personal_wa_pending`, and `email_pending`
  (fixing `test_recent_activity_defers_before_llm_claim_or_cooldown` so VPS
  deploy gate passes) while preserving `proactive_prompts` recording for
  delivered `todo_overdue` signals. Clarified `native/host/HEARTBEAT.md` so
  `todo_urgent`/`todo_overdue` reminders explicitly frame already-saved todos
  instead of ambiguous "perlu dicatet" phrasing. Added regression test in
  `native/tests/test_proactive.py`. Frozen files untouched.

- **2026-12-22, Dev workflow upgrade Approach 3 (opt-in Route A/B loop-judge,
  expanded worker_skills, WA pre-plan discovery & Tier-2 scope; loop-judge
  approved in 2 rounds).** Added strictly opt-in Fresh Zero-Memory Judge
  (`judge=false` default, triggered only on explicit owner request) for Route A
  (`workflow_tool.py`, `workflow.py` defensive `ALTER TABLE` migrations,
  `workflow_sandbox.py` `build_judge_args` with `--ro-bind` worktree and
  per-round ephemeral state dir, `workflow_supervisor.py`
  `judging`/`revise`/`exhaust` loop with `judge_max_rounds=4`,
  `judge_runtime_seconds=900` in `model_tiers.json`) and Route B (standalone
  stdlib `native/scripts/vps_judge_loop.py` with Linux `bwrap --ro-bind` and
  post-Judge `git status --porcelain` mutation guard). Expanded
  `native/worker_skills/` with `safe-refactoring.md`,
  `api-and-interface-design.md`, `judge-rubric.md`, `build-error-resolver.md`,
  and `frontend-design.md` (registered in `using-skill.md`). Updated
  `skills/john-self-update/SKILL.md` and `skills/john-coding-router/SKILL.md`
  with lightweight WA pre-plan discovery and explicit-only `loop-judge`
  triggers. Extended Tier 2 (`workflow_scope.py`, always `setujui`-gated) to
  `native/host/HEARTBEAT.md` and `native/scripts/pair_*.py`. Design saved at
  `.plans/john-dev-workflow-upgrade-design.md`. Zero npm deps, Python stdlib
  only, frozen files untouched.

- **2026-12-22, Multi-account read-only Email listener & high-touch JARVIS
  proactive engine (loop-judge approved in 3 rounds, local-verified).**
  Added `email_store.py`, `email_adapters.py` (`GmailApiAdapter` `gmail.readonly`
  + `ImapAdapter` `EXAMINE`/`BODY.PEEK[]` + deterministic `.ics` parser),
  `email_privacy.py` (OTP/2FA/password-reset exclusion + bank/card masking),
  `email_triage.py` (zero-tool Policy Gate, audit/1-message undo, billing
  `notify_owner` + pending confirm, owner-scoped updates, `task_type='acara'`),
  `proactive.py` (`proactive_prompts` lifecycle, `bump_followup()` in-place
  `4-6h` updates, 4 trigger domains, cross-source conflicts/missing-link gaps),
  and `native/scripts/pair_email.py`. Wired `heartbeat.py`/`HEARTBEAT.md`
  (email triage + urgent `email_alert` + `proactive_*`), `briefing.py` (pending
  email count), `reflection.py`/`knowledge.py` (`14-day` `knowledge/emails/`
  summaries, `7-day` raw purge), `persona.py` (owner-DM prompt context), and
  owner-DM-only `john_email`/`john_proactive` tools in `schemas.py`/`tools.py`.
  Zero npm deps, Python stdlib only, frozen files untouched. Spec saved at
  `.plans/email-listener-living-agent-spec.md`. Verified: `npm test` 42/42 pass
  (1 skip) and 112/112 standalone Python unit tests pass; VPS pairing and
  `HERMES_SOURCE` integration suite (`test_briefing.py`, `test_plugin_tools.py`)
  pending deployment/push.
