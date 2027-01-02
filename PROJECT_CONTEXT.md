# John Mustard Hermes

Read with `AGENTS.md`, `docs/AI_RULES.md` and `FEATURES.md`. Verify live state separately.

## Locked Decisions (Do Not Revert)
- Keep routine coding transitions internal. Answer status questions naturally.
  DM for decisions, stops and verified outcomes. Only the deployer announces activation.
- Production runs in `native/`: Hermes gateway, John plugins, native cron, `john_hour` and a separate read-only Personal WA sidecar. Legacy `src/` behavior is not the specification for the native runtime.
- Zero npm dependencies; Node.js 22+ built-ins only (ADR 001).
- Frozen files: ONLY `native/host/PERSONALITY.md` requires explicit owner authorization (`frozen.py`, `workflow_sandbox.py`, `john_admin.py`). `SECRETARY_RULES.md`, `SOUL.md`, `OWNER_SOUL.md`, `agenda.py`, `jobs.py`, and `quick_lists.py` are open for autonomous evolution. `native/host/SOUL.md` remains intact for family/group `default` profile and as the base prompt.
- Owner Jarvis profile: `delegation` re-enabled (`max_concurrent_children=3`, `max_spawn_depth=2`), `agent.auto_recovery_cycles=2`, `terminal.timeout=300`, `compression.enabled=true` (`0.50`), `skills.write_approval=false`, `memory.write_approval=false`, `memory_char_limit=8000`, `user_char_limit=3000`.
- `main` is the only live branch, for John and for manual coding (owner decision, 2026-12-27). John publishes through `john_workflow` without force. `workflow_supervisor.py` rebases onto a moved `main`, retests at most twice (durable stage `retest_pending`, run once the new `main` is live), keeps main's copy of `PROJECT_CONTEXT.md` on conflict and stops on any other conflict (`rebase_conflict`). It waits up to 30 minutes while the baseline is deploying. Never use `[skip ci]` on `main`. Only trusted transient Git reads before push schedule automatic recovery (blocked/network_retry_pending, shared evidence budget of 2 then 10 minutes). Exhaustion stops at publish_failed. Never retry uncertain push effects. Pre-push failures keep `uncertain_effects=false` and store an allowlisted `publish_error_code` (also `publish_error` for compatibility) for owner notices. Raw push errors stay out of evidence.
- Autonomous code changes need a test. Fewer assertions in an existing test send the job back to the worker (`missing_test_coverage`). Dropping old behavior needs a manual plan with owner approval.
- Coding: explicit delegate requests, features, bugfixes, refactors, new projects and John repo changes go to `john_workflow`. Automatic commits use the sanitized task title and trailing task ID (72 characters total), falling back to `fix(john): prepare owner request <id>` for empty titles. One-off scripts, scraping and small commands run directly.
- Direct DM shortcut `gas` is removed from `workflow_dm.py` (`acc`, `lanjut`, `setujui` remain).
- `workflow_verify.py` pins `UserKnownHostsFile` when `github_known_hosts` exists and supports `JOHN_GITHUB_SSH_KEY`.
- Recovery: five failed starts in five minutes trigger `john-watchdog.service`, whose script is a root-owned copy in `/usr/local/lib/john-native/` (reinstall it when `boot_watchdog.py` or `release_guard.py` changes). It rolls a new release back once; a failing healthy release is only retried every 15 minutes. `deploy_host.py` takes a verified snapshot (`snapshot.py`, seven kept) before every activation.
- Owner permission (`permission_gate.py`): only owner DM and authenticated Desktop can disable general host prompts via owner `config.yaml` → `john_permission_gate` (`uang`, `pesan`, `akses`, strict booleans, default true). Unknown keys or invalid config keep all checks on. Permanent deletion (`hapus`) always asks. Cron and laptop retain full policy. One approval per call (`ya`/`batal`, silence denies) via `request_tool_approval` even with `approvals.mode: off`. Other chats cannot use host tools. Never sync John-written skills to this public repository. The owner also declined a separate private repository (2026-12-28); they stay on the VPS and in its local snapshots.
- `native/scripts/apply_vps_jarvis.py` repairs VPS `~/.ssh/config` (`Host github.com` -> `john-native-github`), creates `~/projects/` & `~/john-workspace/`, cancels stuck tasks, and prints root commands for `john-admin`.
- New on-demand skills in `skills/`: `john-secretary`, `john-jarvis-ops`, `john-web-scraping`, `john-video-pipeline`, `john-laptop-bridge`.
- Laptop access has one path: `laptop` on the VPS (`native/scripts/laptop.py`) opens the SSH forced command `native/laptop/door.ps1`. After each subcommand, `--host` selects `tafu-chan` (default, also legacy `host`) or `rajidut` without fallback. VPS audit records the alias. Keep `hosts` destinations, shared key path and VPS address private in VPS `laptop.json`. RAJIDUT activation requires verified forced command, host key and sandbox SSH/SCP denial. The direct gate matches only `tafu-chan` text. Never use SSH stdin: Windows sshd stalls above ~100 KB and sometimes loses small requests. Requests travel in the SSH command; `put` files are downloaded by the laptop.
- Hermes Desktop uses its own unit `john-desktop` (`serve` on the Tailscale address, port 9119, owner profile). The owner is the server-stamped login (`HERMES_BROWSER_CONTROL_PRINCIPAL` equal to `JOHN_DESKTOP_PRINCIPAL`), never the client-chosen source label. One app window opens several connections, so `keep_login_on_shared_chats` keeps the login of a merged chat only when every connection shares it, and `label_chats_desktop` labels chats the app reopens without a source (else Hermes says `tui` and John refuses the owner); every other chat in that process is refused. Login, address and principal live in `private/desktop.env` on the VPS. Never set `HERMES_DESKTOP` there: it starts a second cron ticker. `lock_updates` refuses the app's one-click server update, since Hermes is pinned. The login also opens the Hermes terminal and config without the gate (owner accepted, 2026-12-28). Off: `systemctl --user disable --now john-desktop`.
- `GET /api/plugins/john/agenda` (`native/plugins/john/dashboard/`) serves the John Island app: `{tasks:[{id,title,due}],events:[{id,title,at}]}`; both also carry `details` (untruncated), `repeats` and `source` (cleaned chat name, never a JID). Same trusted login as Desktop chat (`desktop_owner`): no login 401, any other login or profile refused. Read-only; never log titles.
- Reference folders `knowledge/{reels,omaigoto}` are one-way copies of two private repositories (owner decision, 2026-12-28), pulled by `john-reference-sync.timer` with read-only deploy keys. `john_memory` searches them only when named in `folders`, so they never crowd personal recall, the 400-node graph or lint. The laptop publishes active reel cards only, never media, databases or tokens.
- Todo alerts use `⏰ _[H-1 DEADLINE]_` / `⏰ _[⚠️DEADLINE⚠️]_`, `🔔 *<title>*`,
  then `Senin, DD-MM-YYYY • HH.MM WIB` and optional description in tree branches.
  Neither alert includes a TERLEWAT line. Quick lists retain their overdue badge. Never restore legacy deadline headers, `#tugas` or `#done` footers.
- Agenda: `⏰ H-1 Jam kegiatan!` for H-1/exact one-hour early;
  `⏰ _Waktunya jadwal kegiatan!_` for day-of/custom early. Dashboard startup preserves existing
  `remind_at`, `event_at` and `task_type`. Rewriting times invalidates native cron revisions.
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
  back to storyboard and optional Whisper. `john-whisper` explicitly requests `task="transcribe"` and defaults to `language="id"`. Local language and initial_prompt override caller defaults. STT logs decoding metadata and elapsed time without transcript or prompt text.
- WhatsApp persona: always `Lord Rafid`, never `Mas`; no em/en dashes.
  Mami/Papi and family groups use polite aku/kamu without brainrot.
  Rafid/Karimah/Razita DM and named friend groups use natural satirical WA tone.
  Casual DMs/friend groups: 1-2 sentences, 15-25 words, <150 chars. Roast with one stat and a dry punchline.
- Exactly one WhatsApp ingress, one business writer, one scheduler. Default profile owns transport; owner transport stays disabled. Scheduled owner sends use scoped outbound-only primary-bridge delivery.
- Host tools are for the owner DM and the owner's trusted Desktop login only. Owner group messages retain group privileges.
  Authenticated transport and verified bidirectional phone/LID mappings own
  identity; display names, mentions and quoted authors grant no permissions.
- Authenticated owner DM `john_workflow delegate` / `start` and trusted internal
  jobs use autonomous scope. All regular repo content except the frozen
  `PERSONALITY.md` is open. Explicit manual `plan` retains legacy tiers and approvals.
  Heartbeat deduplicates repeated failures and structured reflection proposals.
  Codex, Agy and OpenCode share read-only guides in bwrap for both repo modes.
  Keep VPS launcher targets read-only via the separate user units in `native/WORKFLOW.md`.
  Private laptop guides exclude Brain and stay outside Hermes profiles and Git.
  Coding skills go to workers only, never to John's own profile (owner, 2026-12-28).
  `workflow_evidence.py` records guides opened, renders UI changes offline for audit and shares lessons from completed jobs within the same repo. Render failures never block jobs. John tells the owner when the UI was unseen.
  Owner DMs announce verification, first network delay, audit, push and stops. Ordinary heartbeat reports unfinished jobs with safe reason codes and a six-hour cooldown. Deploy notices use the matching HEAD subject when supported.
  Option B: use explicit `job_mode="plan-only"` on delegate/start for non-trivial work (read-only, no judge/test_cmd). At completed/plan_ready, owner status by ID yields a SHA-256 checked scratch attachment named `plan-<slug>.md` (56-character title slug, sanitized task ID fallback, numeric suffix for different content). Only verified owner WhatsApp DMs get one supervisor document attempt per claimed transition. Check plan_delivery via status. Failed or uncertain sends yield text without retry. Desktop and unknown origins retain manual retrieval. The supervisor then queues one implement job by itself (owner decision, 2026-12-31). It waits for approval only with `review_first=true`, a `BUTUH KEPUTUSAN:` line or an unreadable plan. A safely stopped autonomous job resumes once, and a stuck one closes with a notice so the queue moves on (`unblock_queue`, owner decision, 2026-12-31). Uncertain effects and edited VPS repos stay open. Money and permanent deletion always ask. Omitted mode and historical jobs remain implement. Manual action=plan stays separate.
  Self-update validation records sanitized locations. Reconciled local repairs keep rejected snapshots off the publish line. Frozen files, uncertain effects and exhausted attempts block retries. Ordinary docs and dashboard HTML/CSS qualify for one immediate transient audit retry. See `native/WORKFLOW.md`.
  Only the supervisor publishes after independent tests, optional judge and John's final chat-model audit. When the test runner or audit is down, `retry_audits` repeats only those checks (2 and 10 minutes), never the finished worker. Success notices need `john_audit.approved` and `acceptance_verified`.
  VPS repo changes stay local. See `native/admin/README.md` for root-managed verification and limited service operations installed separately from Actions.
- DMs have private business scope; each admitted group has shared group scope.
  Restricted callers receive no generic cron or host capability.
- Native cron owns reminders, independent mandatory event H-1 alerts,
  briefings, Sheets retry, heartbeat and reflection. No second scheduler.
- Heartbeat WA/email pushes require `JOHN_HEARTBEAT_INFO_ALERTS=true`. Owner `check_now` keeps both signals.
- Claim before sending. Unknown outcomes require reconciliation, never replay.
  Alert claims remain beyond alert eligibility before pruning; generic time-slot
  claims can expire after two days. Pushed/deployed/transport-confirmed and
  phone-received are distinct states.
- SQLite/Vault own business data; Sheets is a one-way monitoring copy. Keep WAL, parameterized SQL, defensive migrations and private evidence. Shared Markdown/state writes use locks and atomic replacement.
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
- `john_send_wa` (candidate, `outbound_wa.py`) accepts admitted owner DMs and verified owner group sends only. With `pesan: false`, DM send accepts clear literal instructions, replies quoting the owner's own text and fresh requests matching a pending draft. A target-only repeat requires one active draft for that destination. Prepare never sends. Mixed tool calls leave the WA challenge to the backend and retain the permanent deletion gate. Group sends require a fresh natural-language instruction or approval of a matching John draft receipt (five minutes, in memory). Member text is ignored. Single-number vCards require bridge_helpers.js metadata from bridge_resilience.py. wa_intent.py checks intent and arguments via isolated Hermes approval before SQLite. Failure stops delivery. Validated sends with owner `pesan: false` can send directly, otherwise confirm privately in owner DM within five minutes. Group tools get status only. Owner backend uses default bridge. SQLite `wa_outbound_requests` clears content on claim/cancel/expiry and reconciles stale rows on access. Never retry unknown delivery automatically.
- WhatsApp outbound (`mentions.py`) cuts internal `shared_delivery._LABEL` echoes and repeated long blocks before chunking. Only ordinary replies get a fallback. Bridge and standalone reject fully blocked text or captions without a delivery receipt.
- `native/plugins/john/`: identity/store, business tools, media, persona, inbound hooks, delivery, heartbeat/reflection/learning/evolution.
- `john_hour`: daily context resets at 00:00 WIB with 30-minute midnight
  grace, maximum 40 active turns. Archives/business records remain.
- `group_context.py`: passive admitted-group observation, 40-message/4,800-char
  buffer and daily logs. Human messages queue during active group turns.
- Group replies require bot mention, reply to bot, or word `john`. Previous
  hybrid classifier/vocative-only policies are superseded. Exact list requests
  run without an LLM; quoted list mappings work only in their original chat.
- `native/personal_wa/listener.mjs`: separate `john-personal-wa` service,
  loopback GET-only control API, `personal_wa.db` separate from `bot.db`.
- Owner DM raw WA recall ranks literal, all and partial terms within active whitelist. Memory chat hits are summaries. Audit session FTS row IDs offline with `native/scripts/audit_session_search.py`.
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
  reminders use `task_type='acara'`. On-demand `john_email` `search` checks local 7-day cache then live read-only fallback (`read_thread` bounded,
  untrusted data). Nightly `knowledge/emails/<account_label>/YYYY-MM-DD.md`
  summaries retain 14 days (owner-DM-only).
- `proactive.py`: High-touch JARVIS Living Agent prompt engine with
  `proactive_prompts` lifecycle (`open`/`answered`/`snoozed`/`dismissed`),
  uncapped check-ins outside `21:00-08:00 WIB` quiet hours (`urgent_bypass_quiet_hours`
  default `false`), 10-min active-chat defer for non-urgent nudges, and `4-6h`
  gentle follow-ups updated in place via `bump_followup()`. Covers pending
  confirmations (WA #1 + Email), overdue/undated/post-event/commitment
  check-ins (`evolution.due_commitments`), cross-source conflicts/missing-link
  gaps, and open-loop DM/memory prompts. Settled or snoozed prompts are not raised
  again. Owner-DM-only context injection and `john_proactive` tool (`list_open`, `answer`, `snooze`, `dismiss`).
  Pending WA summaries use `chat name: snippet` (fallback name `WhatsApp`).
  The pending ID stays in `fingerprint` and `ref_ids`.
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
  and `chat_daily_log` seven days. Naive timestamps mean UTC. Keep newest turns.
  Owner episodes keep five points at most (eight for 49+ turns). A recurring lesson
  citing two distinct owner turns takes priority before truncation. Corrections still require indexed owner evidence.
  With learning on, owner-only `learned/episode_highlights.md` keeps redacted
  lead points from 49+ turn days and expiring episodes (latest 25 dates).
  SQLite mirrors refresh only on matching saved hashes, preserving manual edits.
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
  until configure. Debounce 120s, urgent filter before LIMIT 30, OCR max two items/tick.
- WA alerts cover 14 hours. With info alerts enabled, send one complete alert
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
  and `setujui <task_id> <sha12>`. Manual approval is bound to task, owner, candidate,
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
- Sheets uses actual send time WIB and original chatlog. Finance retains category/nominal and private per-user photo folders. No invented times/evidence links or public sharing.
- Optional owner Calendar sync (not activated here) uses separate OAuth, scoped SQLite links and native cron. See `native/SECRETARY_FLOW.md` for bootstrap, conflicts and recovery.
- Independent Firecrawl workspace stays separate: `native/firecrawl-ui/`, workspace loopback3102/engine3002, owner Cloudflare Access, persistent activity.

## Verification and Release Workflow

1. Record branch/status/staged changes/remotes; preserve unrelated work.
2. Before behavior/output changes run `git log -n 5 -p -- <file>`; read callers.
3. Run `npm test` (`node --test tests/*.test.js`) and affected Python modules. This npm script no longer runs deleted runner/legacy bridge suites.
4. A full VPS run takes about 100 s on 2 busy cores, so do not parallelize it there. Full Hermes integration uses the pinned source/dependency interpreter and `python native/scripts/test_runtime.py --source <pinned-Hermes-source>`. It creates a disposable profile and strips service settings. Upstream pin:
   `native/upstream.lock.json`, `4e724ccad491be155fb7cbb8e64eaaee059bf80d`.
5. Review diff/callers, whitespace and frozen-file boundaries. Reconcile this snapshot; stage task-owned paths only; commit and push directly to `main` unless the owner explicitly requests a separate branch.
6. Pushes to main trigger CI and the forced-command native receiver/deployer. Check Actions/ledgers/health before claiming deployment. Receipt is separate. Already installed+active dashboard shares the tested release, with tracked
   unit refresh, asset verification and unit/link rollback on failure; absent or inactive dashboard stays untouched. Pruning protects its fallback release.

References: `native/SECRETARY_FLOW.md`, `native/PER_MESSAGE_CONTEXT.md`, `native/OWNER_ROUTING.md`, `native/WORKFLOW.md`, `native/MANUAL_DEPLOY.md`, `native/HOST_MIGRATION.md`, `native/MERGE_AUDIT.md`, `native/FIRECRAWL.md`,
`docs/plans/personal-wa-source-of-truth-spec.md`.

## Current Status & Next Steps
- Hermes Desktop (plan `docs/superpowers/plans/2026-12-28-john-hermes-desktop.md`): live and proven in the real app since `1aeafb8` (2026-12-28): laptop check, a task with WhatsApp reminders, and a permanent delete refused then allowed. Left: watch for one day that reminders arrive once and RAM stays stable (645 MB). Side tasks in the app (`/btw`, `/background`) cannot use John or host tools.
- Jarvis phase 1 is live and proven end to end since `20f4509` (2026-12-27). The old root policy is backed up in `/root/john-policy-20261227/`.
- Phase 2 (plan `docs/superpowers/plans/2026-12-28-john-jarvis-phase-2.md`): gate, snapshots and root-owned watchdog are live since `31de5df` (restore drill 82,015 rows, broken-release drill passed). `sudo` opens for `john-native.service` only; coding workers keep `NoNewPrivileges`. The owner accepted a real `ya` and `batal` prompt in the DM (2026-12-28). Approval wording is Indonesian through the plugin locale API (`PROMPT_TEXT`). Phase 3, laptop (plan `docs/superpowers/plans/2026-12-28-john-jarvis-phase-3.md`): door, log, refusals, switch and a 20 MB `laptop put` are proven live, the old HTTP bridge is gone, and the owner accepted a real DM request (2026-12-28).
- Known limits: steering or cancelling a job during its retest, or an identical owner commit, ends as an uncertain failure or an aborted tick. Nothing is pushed.

## Recent Checkpoints
- 2026-12-31: Owner decision: in the owner DM or Desktop, John sets, changes or resets the owner's own passwords and PINs with a value sent in chat (`OWNER_SOUL.md`), and enters the reply code of a CLI login he started for the owner's own account. He never repeats or stores the value. Bank PINs, other OTPs, cards, other people's accounts and indirect requests stay refused. The `akses` permission prompt is unchanged. The refusals most likely came from the `browser_vault` tool text (never type or repeat a password or code), which is about browser pages. A running chat keeps the system prompt it started with, so an `OWNER_SOUL.md` change needs `/new` in the DM. Not yet seen in a real DM.
- 2026-12-31: "Repetition Detected" fixed at its cause. Hermes joins mirrored notices onto the previous assistant reply, so the model copied the `[Pesan otomatis John...]` label until the stream was cut (one 68,508-character loop was not caught). `keep_labels_out_of_replies` (llm_execution middleware) shows notices on the user side at request time and keeps the reply before an imitated label. The database keeps its rows. `status recent=true` fell from 38,500 to 6,704 characters on the live queue. The upstream detector is unchanged. Pinned suite on the VPS before merging `fb9b254`: 1,149 run, 7 skipped, no failures. npm 43 passed (1 skipped). Not yet seen in a real DM.
- 2026-12-31: Audit stalls fixed after job `t_c0466f4d`. The audit rejected its binary fonts, so the stop was permanent, not a passing outage. The false "Audit lulus" was written by the chat model imitating John's delivery label. It never reached WhatsApp but stayed in history, so `drop_imitated_label` now cuts it before storage. Pinned suite on the VPS: 1,146 run, 7 skipped, no failures. npm 43 passed (1 skipped).
- 2026-12-31: John asks less (owner request): settled prompts stay quiet, plans continue by themselves, a safely stopped job resumes once, a stuck one closes itself, prompts and skills say act then report. Pinned suite on the VPS: 1,135 run, 7 skipped, no failures. npm 43 passed (1 skipped). No real plan has gone through it yet. A gateway restart mid-job still counts as uncertain and waits.
- 2026-12-29: The owner rejected the mustard ASCII dashboard remake (`2d492f7`) and had it reverted the same day. Keep the monochrome look in `docs/DESIGN.md`; show a picture and get a yes before any new redesign. Two fixes stay: the network-first service worker, and overlapping memory reads wait for the index lock instead of answering 503.
