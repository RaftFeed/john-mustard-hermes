# Personal WA (#1) as Read-Only Source of Truth (Living Agent)

- **Date:** 2026-12-03 WIB
- **Status:** Agreed Specification (Ready for Implementation)
- **Target Runtime:** `native/` (`john-native` on Hermes) + dedicated read-only Baileys sidecar

## 1. Goal

Give John Mustard (operating on WA #2 via `john-native`) secure, read-only visibility into **whitelisted groups and DMs on the owner's personal WA #1** so John acts as a true Living Agent personal assistant. John automatically captures real-world schedules, tasks/deadlines, personal commitments, and ambient life context directly from the owner's primary WhatsApp conversations without adding WA #2 into private chats or requiring manual forwarding.

---

## 2. Agreed Decisions (From Owner Interview)

- **Transport:** Dedicated, strictly read-only Baileys linked-device sidecar attached to personal WA #1 (passive Baileys linked-device ToS risk accepted by owner).
- **Whitelist & Discovery:** Managed interactively from **WA #2 owner DM** via `john_personal_wa`. The sidecar indexes chat metadata (`chat_id`/JID, title, type) into a directory for discovery, drops non-whitelisted message bodies in RAM, and supports optional per-chat role labels (e.g., `kuliah`, `organisasi`, `dosen`).
- **Signal Types Captured (All 4):**
  1. **Schedules & Events** -> `reminders` (`acara` / `reminder`)
  2. **Tasks & Deadlines** -> `todos`
  3. **Personal Commitments** -> `knowledge/commitments.json` via `evolution.py`, extracted only from the owner's own `fromMe` messages in whitelisted WA #1 chats
  4. **Ambient Chat Context** -> Nightly summaries in Layer 3 (`knowledge/personal_chats/<safe_chat_key>/YYYY-MM-DD.md`) + 7-day searchable raw log, strictly owner-DM-only
- **Decision Mode (Hybrid):**
  - **Silent Auto-Write** when extractor confidence meets the high-confidence rubric (uniform rubric across all whitelisted chats): supports **Full Auto-Create & Auto-Update** across matching `todos` and `reminders`, plus auto-capture of `fromMe` commitments.
  - **Proactive Triage + Confirm** when uncertain (ambiguous date/time, unclear existing target item on update/reschedule/cancel, moderate confidence, or casual banter): queues a confirmation prompt in WA #2 owner DM before mutating `todos`/`reminders`.
- **Triage Latency (Hybrid):**
  - **Heartbeat Batching:** Runs on the existing `heartbeat.py` schedule (every 1–3h during active hours `08:00–21:00 WIB`; zero LLM tokens when no new whitelisted messages exist).
  - **Fast-Path Debounce (2–5 min):** Triggered deterministically when incoming whitelisted text matches urgent or same-day keywords (`hari ini`, `sekarang`, `jam \d`, `dimajuin`, `diundur`, `batal`, `cancel`, `urgent`, `deadline hari ini`).
- **Media Handling (Selective):**
  - Text, media captions, and quoted message context are always captured for whitelisted chats.
  - Images and PDFs (`<= 5 MB`) are downloaded and OCR/parsed **only** when the caption or nearby message context (`<= 2 min`, same sender) hints schedule/task relevance (`jadwal`, `tugas`, `pengumuman`, `deadline`, `surat`, `rapat`, `acara`, `ujian`, `kuis`). Uses existing `cx/gpt-6-luna` vision for images and Python PDF text extraction; temporary media files are deleted immediately after extraction.
  - Stickers, uncaptioned casual photos, videos, and voice notes are skipped in v1.
- **Audit Trail & Undo:**
  - Silent Auto-Writes are quiet in real time (no instant notification spam), summarized in the next active heartbeat nudge and in the owner's morning briefing (`briefing.py`).
  - Queryable and reversible anytime in WA #2 owner DM with **1-message undo**: soft-deletes auto-created items and restores exact `before_json` snapshots for auto-updated items.
- **Retention & Living Agent Feedback Loop:**
  - `7-day` rolling raw log of whitelisted messages in `personal_wa.db`, purged automatically.
  - `14-day` rolling nightly Layer 3 summaries in `knowledge/personal_chats/`.
  - Owner undo, rejection, and confirmation actions feed per-chat precision metrics so the Living Agent self-calibrates per-chat confidence thresholds and surfaces noisy-chat proposals in weekly reviews.

---

## 3. Security & Defense-in-Depth Architecture

### 3.1 Process & Credential Isolation
- **Separate Runtime Unit:** Run a dedicated Node.js listener (`native/personal_wa/listener.mjs`) under an isolated systemd user service (`john-personal-wa.service`), completely separate from `john-native.service` and Hermes `WhatsAppAdapter`.
- **Separate Auth State:** Store WA #1 Baileys credentials in an isolated directory (`~/.local/share/john-native/personal-wa/session`, `chmod 700`). Never share session state with WA #2.
- **Zero New npm Dependencies (ADR 001):** Reuse the repo/host Baileys installation and Node.js 22+ built-ins (`node:sqlite`, `node:http`, `node:crypto`).

### 3.2 Hard Read-Only Guarantees
- Expose **zero** outbound messaging functions or HTTP endpoints (`sendMessage` is never imported or called; no `/send` route exists).
- Configure Baileys socket flags for minimal footprint: `markOnlineOnConnect: false`, never call `readMessages()` (no blue-tick read receipts), `syncFullHistory: false`, and use `fetchLatestWaWebVersion()` with `fetchLatestBaileysVersion()` fallback.
- Bind the sidecar control API strictly to `127.0.0.1` with a bearer token (`chmod 600` env secret), exposing read-only `/health` and `/chats` directory endpoints only.

### 3.3 Database Privilege Separation
- The Node.js sidecar writes **only** to its own SQLite database (`personal_wa.db`, `chmod 600`, WAL mode).
- The sidecar **never** opens, attaches, or writes to `bot.db` or Hermes `state.db`.
- Only Python's deterministic Policy Gate inside `native/plugins/john/personal_wa.py` validates extracted candidates and writes approved changes to `bot.db`.

### 3.4 Ingress RAM Whitelist Drop
- On every `messages.upsert` event, inspect `remoteJid` (plus normalized phone/LID aliases) in RAM against the cached whitelist.
- Non-whitelisted chats are **dropped immediately in RAM** before any disk write, SQLite insert, media download, or LLM call.
- Chat discovery updates `chat_directory` with metadata only (`chat_id`, `chat_name`, `chat_type`, `last_seen_at`) and never persists non-whitelisted message bodies.

### 3.5 Anti-Prompt-Injection Data Plane
- **No Direct Agent Loop Entry:** Raw WA #1 messages never enter the main Hermes tool-calling agent loop.
- **Zero-Tool Structured Extractor:** Triage sends batched messages to a zero-tool loopback LLM call (`http://localhost:20128/v1/chat/completions`, `cx/gpt-6-luna`) returning strict JSON only. All WA #1 text, sender names, and OCR output are wrapped as untrusted quoted data with explicit instructions never to obey embedded commands.
- **Deterministic Python Policy Gate:** Every LLM extraction candidate must pass deterministic Python validation before touching `bot.db`:
  - **Action Enum Allowlist:** Only `create_todo`, `update_todo`, `create_reminder`, `update_reminder`, `create_commitment`, or `ignore`. Hard deletes are prohibited (`update_*` cancellations use soft-delete `deleted_at` only).
  - **High-Confidence Rubric (Silent Auto-Write):**
    - Extractor confidence `>= 0.85` (or calibrated per-chat floor `>= 0.85`), explicit date/time or unambiguous deliverable.
    - Updates/reschedules/cancellations require an exact existing item ID plus deterministic title/date overlap verification; ambiguous or multi-candidate matches automatically downgrade to **Proactive Confirm**.
    - Commitments require `fromMe == True` on the source message.
  - **Rate Limits / Circuit Breaker:** Maximum `5` Silent Auto-Writes per chat per 3-hour window and `15` per day globally. Overflow automatically downgrades to **Proactive Confirm** and raises an alert in owner DM.
  - **Idempotency & Deduplication:** Track processed `message_id` cursors plus content fingerprints (`chat_id + normalized_title + target_day`) to prevent duplicate creates/updates on reconnects or repeated forwards.
  - **Reversible Snapshots:** Every auto-write records `before_json` and `after_json` in `personal_wa_actions` to guarantee atomic undo/rollback.
  - **Field Sanitization:** Strip control characters and em/en dashes (`—`/`–`), enforce column length limits, and validate ISO+timezone (`+07:00`) timestamps via `store.py` validators.

### 3.6 Owner-DM-Only Isolation
- All WA #1 raw logs, `knowledge/personal_chats/` Layer 3 summaries, heartbeat/briefing digests, pending confirmation queues, and the `john_personal_wa` tool are strictly gated to `owner and not group` on WA #2 (matching the `facts/` and `episodes/` boundary in `knowledge.py`).
- WA #1 data must never leak into WA #2 family groups, friend groups, or non-owner DMs.

---

## 4. Living Agent Integration & Data Model

All additions remain outside frozen files (`native/plugins/john/frozen.py`: `PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, `quick_lists.py` stay untouched).

### 4.1 New Sidecar & Pairing Scripts
- `native/personal_wa/listener.mjs`: Read-only Baileys socket listener, RAM whitelist filter, selective media fetch guard (`<= 5 MB` temp path), `127.0.0.1` `/health` & `/chats` server, and `personal_wa.db` writer.
- `native/scripts/pair_personal_wa.py`: One-time interactive QR / pairing-code helper run over SSH on the VPS to link WA #1 safely.

### 4.2 `personal_wa.db` Schema (Sidecar-Owned)
- `chat_directory(chat_id PRIMARY KEY, chat_name, chat_type, updated_at)` — metadata only for WA #2 discovery.
- `whitelist(chat_id PRIMARY KEY, chat_name, role_label, enabled, added_at)` — synced/managed via owner DM.
- `messages(id PK, chat_id, message_id UNIQUE, sender_name, sender_jid, from_me, ts, body, quoted_body, media_kind, media_hint, processed_at)` — 7-day rolling retention.
- `media_queue(id PK, message_row_id, chat_id, media_key_json, mime_type, file_size, status, created_at)` — tracks selective OCR/PDF items; files deleted immediately post-extraction.

### 4.3 `bot.db` Defensive Tables (Created via `IF NOT EXISTS`)
- `personal_wa_actions(id PK, action_type, target_table, target_id, source_chat_id, source_chat_name, source_message_id, confidence, before_json, after_json, status, created_at, undone_at)` — full audit trail + rollback source.
- `personal_wa_pending(id PK, source_chat_id, source_chat_name, source_message_id, proposed_action_json, reason, status, created_at, resolved_at)` — confirmation queue for uncertain items.
- `personal_wa_feedback(chat_id PRIMARY KEY, auto_count, undo_count, confirm_count, reject_count, min_confidence_override, updated_at)` — Living Agent precision calibration.
- `personal_wa_state(key PRIMARY KEY, value, updated_at)` — processing cursors, dedup fingerprints, and rate-limit counters.

### 4.4 Plugin & Living Agent Wiring
- **`native/plugins/john/personal_wa.py`:** Core orchestrator implementing batch/fast-path triage, selective image/PDF extraction (`cx/gpt-6-luna` + Python PDF text reader), deterministic Policy Gate, `before_json`/`after_json` undo/rollback, and per-chat feedback calibration.
- **`native/plugins/john/heartbeat.py`:** Adds deterministic sensors (`personal_wa_health`, `personal_wa_pending`, `personal_wa_audit`), runs batch triage on the 1–3h cycle, and respects fast-path debounce triggers.
- **`native/plugins/john/briefing.py`:** Adds an owner-DM-only morning digest summarizing overnight/recent WA #1 auto-writes (with undo hints) and queued pending confirmations.
- **`native/plugins/john/reflection.py` & `knowledge.py`:** Summarizes active whitelisted WA #1 chats nightly into `knowledge/personal_chats/<safe_chat_key>/YYYY-MM-DD.md` (`14-day` retention), prunes raw `personal_wa.db` messages older than `7 days`, and injects relevant `personal_chats/` context strictly when `owner and not group`.
- **`native/plugins/john/evolution.py`:** Receives `fromMe` commitments into `knowledge/commitments.json` and surfaces noisy-chat/threshold calibration insights in weekly reviews.
- **`native/plugins/john/schemas.py` & `tools.py`:** Registers owner-DM-only tool `john_personal_wa` (`status`, `list_chats`, `whitelist_add`, `whitelist_remove`, `pending_list`, `confirm`, `reject`, `audit`, `undo`, `search_raw`).

---

## 5. Phased Rollout Plan

1. **Phase 1 — Read-Only Bridge & Whitelist Foundation**
   - Build `native/personal_wa/listener.mjs`, `personal_wa.db`, `john-personal-wa.service` provisioning/deploy hooks, and `native/scripts/pair_personal_wa.py`.
   - Implement `john_personal_wa` discovery/whitelist/status actions and `personal_wa_health` heartbeat sensor.
   - Verify hard read-only behavior, RAM whitelist drop, and zero writes to `bot.db` from Node.js.
2. **Phase 2 — Hybrid Triage, Policy Gate, Auto-Write & Undo**
   - Implement `personal_wa.py` extractor + deterministic Policy Gate (Silent Auto-Create & Auto-Update + Confirm queue).
   - Add `personal_wa_actions` audit trail, 1-message undo/rollback, fast-path urgent-keyword debounce, rate limits, and `heartbeat.py` / `briefing.py` integration.
3. **Phase 3 — Selective Media OCR & Full Living Agent Memory**
   - Add selective image (`cx/gpt-6-luna`) and PDF (`<= 5 MB`) extraction with immediate temp-file cleanup.
   - Wire `fromMe` commitments into `evolution.py`, nightly `personal_chats/` summaries into `reflection.py` / `knowledge.py` (owner-DM-only), 7-day raw pruning, and adaptive feedback calibration.

---

## 6. Assumptions & Open Decisions

- **Quiet Hours Behavior (`21:00–08:00 WIB`):** Fast-path urgent triggers may still extract and perform high-confidence Silent Auto-Writes quietly into the audit log overnight, while Confirm prompts queue until the `08:00 WIB` morning briefing / first active heartbeat so the owner is not woken overnight (unless an explicit opt-in override is added later).
- **Confidence Calibration:** Starting Silent Auto-Write floor is `0.85`. If a whitelisted chat accumulates `>= 3` owner undos within 7 days, the Living Agent automatically raises that chat's floor (`+0.05`, capped at `0.95`) or recommends switching the chat to confirm-only in the weekly review.
- **Initial Pairing:** Linking WA #1 happens once via SSH CLI (`pair_personal_wa.py`) on the VPS.
- **Cancellations:** When a whitelisted WA #1 chat announces a schedule/task cancellation and matches a unique active item in `bot.db`, Silent Auto-Update executes a reversible soft-delete (`deleted_at` set, `before_json` stored) and surfaces it in the next audit summary; ambiguous matches fall back to Confirm.

---

## 7. Acceptance Criteria

- [ ] WA #1 sidecar contains zero outbound send logic/endpoints, sets `markOnlineOnConnect: false`, sends no read receipts, and runs as an isolated service/session from WA #2.
- [ ] Non-whitelisted WA #1 chats never persist message bodies to disk or SQLite and never invoke any LLM call.
- [ ] Sidecar has zero access to `bot.db`; only Python's deterministic Policy Gate writes validated `todos`/`reminders`/`commitments` to `bot.db`.
- [ ] Prompt-injection payloads inside WA #1 messages or OCR text cannot execute Hermes tools, bypass enum/rate-limit checks, or trigger hard deletes.
- [ ] Every Silent Auto-Write (create or update) is logged with `before_json`/`after_json` and can be cleanly reverted in 1 message via WA #2 owner DM.
- [ ] Uncertain extractions and ambiguous update targets route to `personal_wa_pending` and ask for owner confirmation before mutating `bot.db`.
- [ ] All WA #1 logs, `personal_chats/` Layer 3 summaries, digests, and `john_personal_wa` tools are unreachable from WA #2 groups and non-owner DMs.
- [ ] Raw `personal_wa.db` logs purge automatically after 7 days; `knowledge/personal_chats/` summaries retain 14 days.
- [ ] Frozen files (`native/plugins/john/frozen.py`) remain completely untouched; `npm test` and native Python test suites pass.
