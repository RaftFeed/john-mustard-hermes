# Multi-Account Read-Only Email Listener & High-Touch JARVIS Living Agent

- **Date:** 2026-12-22 WIB
- **Status:** Agreed Specification (Ready for Implementation)
- **Target Runtime:** `native/` (`john-native` on Hermes)
- **Constraints:** Zero npm dependencies (ADR 001); Python stdlib only for email connectors/parsers; frozen files (`native/plugins/john/frozen.py`: `PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, `quick_lists.py`) stay untouched.

## 1. Goal & Scope

Two connected pillars in `native/`:

1. **Passive Read-Only Multi-Account Email Listening:** Give John read-only visibility into **Personal Gmail** and **Campus IPB (`@apps.ipb.ac.id`)** from day 1, modeled on Personal WA #1's isolated database, zero-tool structured extractor, deterministic Policy Gate, and owner-DM-only boundary.
2. **High-Touch JARVIS "Living Agent" Proactive Initiation:** Upgrade John from passive sensor nudges to an active personal assistant that initiates natural DM questions whenever something needs Lord Rafid's confirmation, decision, conflict resolution, or follow-up across WA #1, Email, todos/agenda, commitments, and memory.

---

## 2. Agreed Decisions (From Owner Interview)

### 2.1 Accounts & Read-Only Connection (Day 1)
- **Scope:** Personal Gmail + Campus IPB (`@apps.ipb.ac.id`) behind a pluggable `EmailAdapter` interface so extra providers can be added later without changing triage or memory logic.
- **Primary Adapter — Gmail API (`gmail.readonly` OAuth2):**
  - Implemented with Python stdlib `urllib.request` (zero external dependencies).
  - Server-enforced hard read-only: Google blocks send/modify/delete even if the VPS is compromised.
  - Native `category:primary` query and `historyId` incremental delta sync (low bandwidth).
  - OAuth consent screen switched to **In Production** so refresh tokens do not hit the 7-day Testing expiry (unverified personal app bypasses once at setup).
- **Fallback Adapter — IMAP (`imaplib`):**
  - Used if campus Google Workspace blocks external unverified OAuth apps or as backup for other IMAP providers.
  - Opens mailboxes strictly with `EXAMINE` (read-only) and fetches with `BODY.PEEK[]` (never marks messages read or modifies flags).
  - Uses `X-GM-RAW "category:primary"` on Gmail/Workspace servers.

### 2.2 Filtering & Hybrid Action Mode (Matching WA #1)
- **Primary Inbox Only:** Filter to `category:primary` and skip Spam, Trash, Promotions, Social, and bulk marketing/newsletters via deterministic headers (`List-Unsubscribe`, `Precedence: bulk|list`, `Auto-Submitted`).
- **Hybrid Extraction Mode:**
  - **Silent Auto-Write** (confidence `>= 0.85`, explicit date/time or unambiguous deliverable): creates/updates `todos` or `reminders` in `bot.db` with `before_json` / `after_json` audit trail and 1-message undo.
  - **Proactive Confirm** (confidence `0.55-0.84`, ambiguous existing target on update/reschedule/cancel, missing details, or financial/billing items needing confirmation): queued in `email_pending` and proactively asked in owner DM.
  - **Instant Urgent Alert** (`notify_owner`, confidence `>= 0.75`): same-day deadlines, class/meeting reschedule or cancel, Zoom/Meet links, urgent advisor/campus mail, or payment due today. Delivered via `john.heartbeat.urgent` (`*/5`).

### 2.3 Privacy, Security, Attachments & Retention
- **Hard OTP / Auth Exclusion:** Deterministic pre-LLM filter and redactor in `email_privacy.py` drops or strips OTPs, 2FA codes, password resets, and login magic links **before** any LLM call, SQLite snippet storage, or Layer 3 memory write.
- **Attachments:**
  - **`.ics` Calendar Invites:** Parsed deterministically at zero LLM cost (summary, start/end converted to WIB, location, URL, `STATUS:CANCELLED`).
  - **Selective PDF & Image Attachments (`<= 5 MB`):** Processed only when subject/body/filename hints schedule, task, announcement, surat, or billing relevance. Reuses `cx/gpt-6-luna` vision for images and existing Python PDF text extraction; temp files are deleted immediately after parsing.
- **Financial / Billing Alerts:** Detects invoices, UKT/tuition, subscription due dates, and bank/e-wallet notifications. Redacts raw account/card numbers before storage or LLM calls and surfaces them as urgent alerts or pending items.
- **Retention & Isolation:**
  - `7-day` rolling raw cache in isolated `email.db` (`chmod 600`, WAL mode).
  - `14-day` rolling nightly Layer 3 summaries in `knowledge/emails/<account_label>/YYYY-MM-DD.md`.
  - Strictly owner-DM-only (`owner and not group`). Never enters WA #2 groups or non-owner DMs.
- **Anti-Prompt-Injection:**
  - Email headers, bodies, and attachment text never enter the main Hermes tool-calling agent loop.
  - Triage uses a zero-tool loopback LLM extractor (`cx/gpt-6-luna`) returning strict JSON only.
  - Deterministic Python Policy Gate enforces action enum allowlist (`create_todo`, `update_todo`, `create_reminder`, `update_reminder`, `notify_owner`, `ignore`), soft-delete only, per-account and global rate limits/circuit breaker, dedup by `message_id` + content fingerprint, ISO `+07:00` validation, and dash cleanup (no em/en dashes).

### 2.4 Living Agent Proactive Initiation (High-Touch JARVIS)
- **4 Proactive Trigger Domains:**
  1. **Active Follow-Ups on Pending Confirmations:** Keeps tracking unresolved WA #1 and Email pending items until Rafid confirms, rejects, or snoozes.
  2. **Overdue / Undated / Post-Event / Commitment Check-Ins:** Proactively checks in naturally (e.g., *"tugas X udah beres belum?"*, *"todo Y belum ada deadline, mau diset kapan?"*, *"rapat tadi ada tindak lanjut?"*).
  3. **Cross-Source Conflicts & Gaps:** Flags clashes or mismatches across Email, WA #1, and `bot.db` (conflicting schedules/deadlines, duplicates, missing deadline/location/link).
  4. **Open-Loop Chat Follow-Ups & Memory Questions:** Surfaces unresolved topics from recent owner DM, fact updates/contradictions, staged skill drafts, and frozen-core proposals.
- **Cadence & Persistence:**
  - **High-touch JARVIS with no hard daily cap on check-ins.**
  - Quiet hours: `21:00-08:00 WIB` for non-urgent proactive check-ins. Urgent alerts fire ASAP during the urgent window (`07:00-20:00 WIB`, configurable).
  - Active-chat politeness: keeps the 10-minute owner-DM active-conversation defer for non-urgent nudges so John does not talk over Rafid while he is actively typing.
  - Follow-up persistence: unanswered items gently re-surface after `4-6h` with natural wording variation (no robotic repetition) until confirmed, dismissed, or snoozed.
- **Natural Conversational Reply UX:**
  - Every proactive message creates a lightweight record in `proactive_prompts` (`bot.db`) linked to underlying pending confirmation IDs, todo IDs, event IDs, commitment IDs, or conflict IDs, and mirrors into owner-DM context via `shared_delivery.py`.
  - Rafid replies naturally in DM (e.g., *"iya gas masukin"*, *"skip no 2, yang 1 pindah besok jam 5"*, *"udah beres"*, *"ingetin lagi nanti malam"*). John resolves the referenced items directly via tools without requiring raw IDs or rigid commands.
  - Persona constraints remain locked: address Rafid as `Lord Rafid` (never `Mas`), natural satirical Gen Z WA DM tone, no em dash or en dash.

### 2.5 On-Demand Email Lookup (Owner DM Only)
- **Conversational Topic Queries:** Rafid can ask John anytime in owner DM to check emails by topic, sender, organization, or meeting name (e.g., *"cek email soal meeting X, siapa pengirimnya, organisasinya, sama link meetingnya"*).
- **Two-Tier Read-Only Lookup:**
  1. Checks local `email.db` (last `7 days`, fast, offline).
  2. Falls back to **live read-only search** across Personal Gmail + Campus IPB via `EmailAdapter.search_live()` (Gmail API `q=` / IMAP `X-GM-RAW`) when the email is older than `7 days` or absent from local cache.
- **Structured Output Fields:** Sender name/email/domain (organization), subject, WIB timestamp, extracted meeting links (Zoom, Google Meet, Microsoft Teams, Webex), `.ics` calendar details, attachment metadata, and a bounded body/thread excerpt.
- **Safety Preserved:** Every on-demand lookup still passes through `email_privacy.py` (blocks OTP/2FA/password-reset emails, redacts raw card/account numbers) and wraps fetched email text as untrusted data so embedded instructions are never obeyed. Strictly owner-DM-only (`owner and not group`).
- **Meeting-Prep Tie-In:** When an upcoming calendar event lacks a meeting link, location, or organizer context, John can proactively cross-check matching emails or fetch details on demand.

---

## 3. Architecture & Module Touchpoints (`native/`)

### 3.1 New Email Modules
- **`native/plugins/john/email_store.py`:** Manages isolated `email.db` (WAL, `chmod 600`, parameterized SQL) with tables:
  - `email_accounts(id, label, provider, email_address, enabled, last_sync_at, last_error)`
  - `email_messages(id, account_id, message_id UNIQUE, thread_id, sender_name, sender_email, subject, received_at, body_text, snippet, category, has_attachments, processed_at)`
  - `email_attachments(id, message_row_id, filename, mime_type, file_size, kind, extracted_text, status, created_at)`
  - `email_sync_state(account_id, cursor_key, cursor_value, updated_at)`
  - Automatic `7-day` purge of raw message bodies and attachment text.
- **`native/plugins/john/email_adapters.py`:**
  - `EmailAdapter` base interface (`fetch_new`, `search_live`, `fetch_thread`, `download_attachment`, `health_check`).
  - `GmailApiAdapter` (`urllib.request`, OAuth2 refresh token flow, `category:primary`, `historyId` delta sync, `q=` live read-only search, `threads.get`).
  - `ImapAdapter` (`imaplib`, `EXAMINE` + `BODY.PEEK[]`, `X-GM-RAW "category:primary"` and live `X-GM-RAW` search, read-only thread fetch).
  - Deterministic `parse_ics_attachment()` helper (zero LLM cost).
- **`native/plugins/john/email_privacy.py`:** Deterministic OTP/2FA/password-reset/magic-link detector and redactor plus bank/card number masking.
- **`native/plugins/john/email_triage.py`:** Mirrors `personal_wa_triage.py` patterns:
  - Zero-tool loopback extractor (`cx/gpt-6-luna`) returning strict JSON candidates.
  - Deterministic Policy Gate, rate limits, dedup, audit trail, and 1-message undo.
  - Defensive `bot.db` tables (`IF NOT EXISTS`): `email_actions`, `email_pending`, `email_alerts`, `email_feedback`.
- **`native/scripts/pair_email.py`:** One-time interactive SSH setup helper on the VPS to authorize Gmail OAuth2 or verify IMAP App Password for Personal Gmail and Campus IPB. Stores tokens/secrets in `~/.local/share/john-native/email/` (`chmod 600`, outside Git).

### 3.2 Living Agent Proactive Engine
- **`native/plugins/john/proactive.py`:**
  - Manages `proactive_prompts` table in `bot.db` (`id`, `source_kind`, `ref_ids_json`, `summary`, `status` [`open`|`answered`|`snoozed`|`dismissed`], `asked_at`, `follow_up_after`, `snooze_until`, `ask_count`, `resolved_at`).
  - Cross-source conflict/gap detector comparing Email, WA #1, and `bot.db` todos/reminders.
  - Scanners for overdue/undated todos, post-event outcome checks, open commitments, and open-loop DM topics.
  - Context injector exposing active `open` prompt references only to owner DM so natural replies resolve accurately.

### 3.3 Existing Module Integrations (Non-Frozen Only)
- **`heartbeat.py` & `HEARTBEAT.md`:** Add `email_health`, `email_pending`, `email_audit`, `email_alert`, and `proactive_*` sensors; run uncapped high-touch JARVIS check-ins outside quiet hours (`21:00-08:00 WIB`) while keeping the 10-minute active-chat defer for non-urgent nudges.
- **`briefing.py`:** Include pending email confirmations alongside WA #1 pending confirmations in owner morning briefing.
- **`reflection.py` & `knowledge.py`:** Write `14-day` nightly summaries to `knowledge/emails/<account_label>/YYYY-MM-DD.md`; prune raw `email.db` older than `7 days`; inject `emails/` context strictly when `owner and not group`.
- **`persona.py`:** Inject open `proactive_prompts` context strictly in owner DM.
- **`tools.py` & `schemas.py`:** Register owner-DM-only `john_email` tool (`status`, `list_accounts`, `search` [local 7-day + live read-only fallback with structured sender/org/meeting-link extraction], `read_thread` [bounded privacy-filtered thread read by `message_id`/`thread_id`], `pending_list`, `confirm`, `reject`, `audit`, `undo`, `search_raw`) and `john_proactive` resolution actions (`list_open`, `answer`, `snooze`, `dismiss`).

---

## 4. Phased Rollout Plan

1. **Phase 1 — Multi-Account Read-Only Email Foundation**
   - Build `email_store.py`, `email_adapters.py` (`GmailApiAdapter` + `ImapAdapter` + `parse_ics_attachment`), `email_privacy.py`, and `pair_email.py`.
   - Register `john_email` (`status`, `list_accounts`, `search` [local + live read-only], `read_thread`, `search_raw`) and `email_health` heartbeat sensor.
   - Verify hard read-only behavior, OTP exclusion, multi-account delta sync, and zero writes to `bot.db` from adapters.
2. **Phase 2 — Email Triage, Policy Gate, Attachments & Memory**
   - Build `email_triage.py` with `.ics` + selective PDF/image + billing handling, Policy Gate, auto-write, pending confirmation queue, instant urgent alerts (`*/5`), and 1-message undo.
   - Wire nightly `knowledge/emails/<account_label>/YYYY-MM-DD.md` summaries and `7-day` raw purge in `reflection.py` + owner-DM-only recall in `knowledge.py`.
   - Wire pending email counts into `briefing.py`.
3. **Phase 3 — Unified High-Touch JARVIS Proactive Engine**
   - Build `proactive.py` with `proactive_prompts` lifecycle, cross-source conflict/gap detector, overdue/undated/post-event/open-loop scanners, and owner-DM prompt context injection.
   - Update `heartbeat.py` and `HEARTBEAT.md` for uncapped high-touch check-ins with `4-6h` gentle follow-up variation and natural conversational resolution via `john_proactive`.

---

## 5. Acceptance Criteria

- Both Personal Gmail and Campus IPB accounts sync independently into isolated `email.db` with provider-tagged records and `7-day` raw retention.
- `GmailApiAdapter` requests only `gmail.readonly`; `ImapAdapter` uses only `EXAMINE` and `BODY.PEEK[]` with zero mailbox mutations or read-flag changes.
- OTPs, 2FA codes, password resets, and login magic links are blocked/redacted before LLM triage, SQLite snippets, and Layer 3 summaries.
- Raw bank/card numbers in billing emails are redacted before storage/LLM calls.
- `.ics` invites extract event details accurately without an LLM call; PDF/image attachments (`<= 5 MB`) trigger selectively and delete temp files immediately.
- High-confidence email items auto-write with `before_json`/`after_json` and undo cleanly in 1 message; uncertain items enter `email_pending`; urgent items trigger `john.heartbeat.urgent` alerts.
- No email data, `email.db` records, `knowledge/emails/`, or `proactive_prompts` leak into WA #2 groups or non-owner DMs.
- Owner-DM on-demand topic queries retrieve sender, organization/domain, meeting links, `.ics` details, and bounded excerpts from both recent (`<=7d` local) and older (`>7d` live read-only) emails while still blocking OTP/auth emails, redacting secrets, treating email text as untrusted data, and staying inaccessible in groups/non-owner DMs.
- Unanswered proactive items gently re-surface after `4-6h` without hard daily caps, respect `21:00-08:00 WIB` quiet hours (non-urgent) and 10-minute active-chat defer, and resolve cleanly from natural owner-DM replies.
- All frozen files remain unchanged.
- `npm test` and relevant `native/tests/` Python tests pass in isolation (no live `HERMES_HOME`, credentials, or network).

---

## 6. Open Questions (Confirm Before Phase 1 Coding)

1. **IPB Workspace Policy:** Does `@apps.ipb.ac.id` Google Workspace allow external unverified OAuth2 (`gmail.readonly`) or IMAP App Passwords? Needs a quick live check during `pair_email.py` setup; if IT blocks both, fallback is a selective forwarding rule to Personal Gmail.
2. **Urgent Quiet Hours Bypass:** Should critical urgent alerts (e.g., midnight exam/class change or urgent bank alert) bypass `21:00-08:00 WIB` quiet hours, or stay inside `07:00-20:00 WIB`?
3. **Billing / Financial Default Action:** For bank, e-wallet, subscription, or IPB UKT emails that include a due date, should John default to `notify_owner` only, or also queue a pending `todo`/`reminder` for confirmation?
