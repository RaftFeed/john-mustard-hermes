# Living Agent Batch 5: Proactivity, Real-Time Sync & Cross-Source Polish

**Goal:** Close the remaining Living Agent Paradigm gaps after Batch 1–4 (`0bc0de8`, `6f704b3`, `ccc10ac`, `25cec24`, `d3843f6`, `47a804f`, `HEAD == 598f73d`) without adding bloat or new dependencies:
1. Heartbeat active-chat awareness (`owner_active_recently`) + adaptive fatigue backoff.
2. Real-time WhatsApp tool write -> Layer 3 sync (`john_notes`, `john_contacts`, `john_vault`).
3. Cross-source nightly reflection + grounded commitment auto-closure.
4. Preference store reconciliation (`preferensi_komunikasi_john` vs `knowledge/preferences/`).
5. Weekly contradiction / supersession candidate detection in `run_weekly_review()`.

---

## 0. Hard Guardrails & Prerequisites

**Implementation checkpoint (2026-12-11):** All five components implemented.
Regression coverage is split across `test_living_agent_batch5.py` (tool sync and
safe deletion), `_heartbeat.py`, `_reflection.py`, and `_evolution.py`: 38 new tests.
Final isolated 23-module gate ran 253 tests (252 passed, 1 platform skip);
`npm test` passed 37 tests with 1 runtime-only skip. Implementation `67f17d6`
passed GitHub CI and the official pinned-Hermes gate/deployer in run
`48790058376`; receiver confirmed the requested SHA active with health `connected`.
Actual WhatsApp receipt remains unverified.

Review refinements: commitment closure requires explicit actual completion AND
matching deliverable evidence from the full cited user turn, rejecting negation,
future/conditional/incomplete statements even when the model slices its quote.
Note deletion reconciles only unchanged hash-owned mirrors; manual/unknown files
remain protected. Preference ties match persona's `updated_at DESC,id DESC` order.

> **Read before touching any file:**
> 1. **Required reading:** `AGENTS.md`, `docs/AI_RULES.md`, `FEATURES.md`, `PROJECT_CONTEXT.md`.
> 2. **History check first:** Run `git log -n 5 -p -- <file>` before editing `heartbeat.py`, `tools.py`, `reflection.py`, `evolution.py`, `persona.py`, or `HEARTBEAT.md`.
> 3. **Zero npm dependencies (ADR 001):** Python stdlib only; `package.json` stays untouched.
> 4. **Frozen Core Wall (`native/plugins/john/frozen.py`):** **NEVER** modify `PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, or `quick_lists.py`.
> 5. **Test integrity:** Never weaken or delete existing test assertions; never run tests against live `HERMES_HOME`, live `bot.db`, or live `knowledge/`.

---

## 1. Component 1 — Heartbeat Active-Chat Awareness & Adaptive Fatigue Backoff (`native/plugins/john/heartbeat.py`)

### 1.1 Active-Chat Guard (`_owner_active_recently(home, now_sec, window_seconds=600)`)
- Read `Path(home) / 'state.db'` read-only (`?mode=ro`, `uri=True`, `timeout=5`, `PRAGMA busy_timeout=5000`). Return `False` on missing DB or `sqlite3.Error`.
- Query `messages` joined with `sessions` (`WHERE s.source = 'whatsapp'`, `ORDER BY m.id DESC LIMIT 5`), parsing timestamp via `_to_epoch_seconds` (interpreting naive ISO strings as UTC, matching `reflection.py:290-296`).
- Return `True` if the newest WhatsApp message timestamp satisfies `0 <= (now_sec - ts) <= window_seconds`.
- **Integration in `run_heartbeat` (`heartbeat.py:944-965`):**
  - Urgent `personal_wa_alert` and Monday `weekly_review` **bypass** this guard (never delay urgent Zoom/absen links!).
  - Ordinary LLM-triaged signals (`todo_overdue`, `todo_urgent`, `event_prep`, `memory_hygiene`, `commitment_due`, etc.) defer cleanly when `_owner_active_recently(...)` is `True`:
    `return _record({'status': 'deferred_active_chat', 'fresh_signals': len(fresh)})`
    without consuming cooldowns, claims, or LLM tokens.

### 1.2 Adaptive Fatigue Backoff (`filter_fresh_signals` & `_KEY_COOLDOWNS`)
- Maintain backward compatibility in `filter_fresh_signals(signals, cooldowns, *, now_sec=None)`:
  - Support both legacy float timestamps (`{fp: float_ts}`) and structured entries (`{fp: {'ts': float_ts, 'count': int}}`).
  - For fatigue-eligible kinds (`todo_overdue`, `todo_urgent`, `commitment_due`, `memory_hygiene`), scale effective TTL:
    `ttl = min(max_cap, base_ttl * min(4, 2 ** max(0, count - 1)))`
    (`max_cap = 72 * 3600` for `todo_overdue`/`commitment_due`, `48 * 3600` for `memory_hygiene`/`todo_urgent`).
  - Critical operational signals (`infra_health`, `deploy_failed`, `personal_wa_health`, `logbook_dirty`, `workflow_stalled`, `personal_wa_pending`, `personal_wa_audit`) keep fixed base `COOLDOWN_SECONDS[kind]` without backoff.
- When `run_heartbeat` sends a non-alert/non-weekly nudge, store `{'ts': now_sec, 'count': prev_count + 1}` for each delivered fingerprint; prune entries older than `COOLDOWN_RETENTION_SECONDS`.

---

## 2. Component 2 — Real-Time WA Tool Write Sync (`native/plugins/john/tools.py`)

- In `tools.py` (right after `result = dispatch(...)` at lines `87-103`), add a non-fatal helper `_maybe_sync_knowledge_mirror(store, read_config)`:
  - Trigger only when `(name == 'john_notes' and action in {'save', 'delete'})`, `(name == 'john_contacts' and action == 'save')`, or `(name == 'john_vault' and action == 'save')`.
  - Resolve `kroot_str = (read_config('JOHN_KNOWLEDGE_ROOT', '') or '').strip()`; if empty, resolve `default_knowledge_root(__file__)` — **only run if that directory already exists** (`Path(kroot).is_dir()`), so isolated tests without `JOHN_KNOWLEDGE_ROOT` never create stray directories.
  - Resolve `aliases = owner_aliases(read_config('JOHN_OWNER_IDS', '') or '')` and call `sync_business_knowledge(store, kroot, owner_aliases_set=aliases)` inside `try/except Exception: pass` so a filesystem glitch NEVER breaks a WhatsApp business mutation.

---

## 3. Component 3 — Cross-Source Nightly Reflection & Grounded Commitment Closure (`native/plugins/john/reflection.py`, `native/plugins/john/evolution.py`)

1. **Order & Extra Context in `run_reflection()` (`reflection.py`):**
   - Run `summarize_personal_wa_chats(...)` **before** owner `distill_day(...)`.
   - Build compact `extra_context` dict:
     - `open_commitments`: `[{'id': c['id'], 'text': c['text'], 'created_wib': c.get('created_wib', '')} for c in list_commitments(knowledge_root, status='open')[:10]]`
     - `personal_wa_highlights`: up to 5 bullet lines from today's `personal_chats/*/<today_str>.md` (`<=180` chars each)
     - `completed_todos_count`: count of active `done=1` scoped owner todos in `store` (honest snapshot).
   - Pass `extra_context=extra_context` as an **optional keyword argument** to `distill_day(...)` so all existing 4-positional-arg callers/tests remain 100% compatible.
2. **Grounded Commitment Auto-Closure:**
   - Extend `_REFLECTION_SYSTEM_PROMPT` to allow optional `"fulfilled_commitment_ids": [{"id": str, "turn_index": int, "evidence": str}]` ONLY when an indexed `role == 'user'` owner turn explicitly states the commitment was completed.
   - Validate deterministically in Python inside `run_reflection()` (using a helper `_apply_fulfilled_commitments(root, open_commitments, turns, candidates)`):
     - `cid` must exist in `open_commitments`.
     - `type(turn_index) is int` and `0 <= turn_index < len(turns)` and `turns[turn_index].get('role') == 'user'`.
     - Require explicit completion signal in `turns[turn_index]['text']` (`udah`, `sudah`, `beres`, `selesai`, `kelar`, `done`, `terkirim`, `dikirim`) OR lexical overlap (`>=1` non-stopword 4+ char token from commitment text).
     - Call `evolution.close_commitment(root, cid, status='done')` and record `closed_commitments` in the reflection result.

---

## 4. Component 4 — Unify Preference Storage (`native/plugins/john/persona.py`, `native/plugins/john/reflection.py`)

- Eliminate split-brain between SQLite `notes` (`key='preferensi_komunikasi_john'`) and `knowledge/preferences/{stem}_comm.md`:
  1. In `reflection.py` (`run_deterministic_hygiene`): if owner has a non-empty `preferensi_komunikasi_john` in SQLite `notes`, sync a bounded managed header/bullet in `preferences/{owner_stem}_comm.md` via `_sync_sqlite_mirror` (or dedicated `<!-- john:sqlite-pref -->` block preserving manual `- [...]` bullets!).
  2. In `persona.py:259, 276-279`: if `data['communication_preference']` is already non-empty and its exact text appears inside `[PREFERENSI]` of `knowledge_base`, avoid repeating stale duplicate lines (keep `communication_preference` authoritative).

---

## 5. Component 5 — Weekly Contradiction / Supersession Candidates (`native/plugins/john/evolution.py`)

- In `run_weekly_review()` (`evolution.py`):
  - Collect up to 20 active `facts/*.md` files (sorted by `updated_at`/mtime desc, `<=220` chars excerpt each) as `active_facts_snapshot` inside `payload_obj`.
  - Allow optional `"supersede_candidates": [{"old_path": str, "new_path": str, "reason": str}]` in the weekly LLM structured JSON output.
  - **Never auto-supersede silently:** validate both `old_path` and `new_path` exist via `_safe_rel_path(root, ...)` and are active; append a short `## Kandidat Superseded (Perlu Konfirmasi Owner)` section to `weekly-YYYY-Www.md` and return `supersede_candidates` in the `run_weekly_review()` result dict so Lord Rafid can review via Monday heartbeat or `Graf Memori`.

---

## 6. Component 6 — Isolated Regression Tests & Verification Gate

Create `native/tests/test_living_agent_batch5.py` (using `unittest` + `tempfile.TemporaryDirectory`, zero live paths):
1. `run_heartbeat` returns `deferred_active_chat` for ordinary nudges when `state.db` has a WhatsApp turn within 600s, while still delivering `personal_wa_alert` and Monday `weekly_review`.
2. `filter_fresh_signals` scales TTL for repeated `todo_overdue`/`memory_hygiene` dict entries, preserves backward compatibility with legacy `{fp: float}` entries, and keeps `infra_health` unscaled.
3. `tools.execute('john_notes', {'action': 'save', ...})` and `john_contacts` trigger `sync_business_knowledge` when `JOHN_KNOWLEDGE_ROOT` exists, and succeed normally even if sync raises `OSError`.
4. `run_reflection` passes `extra_context` (`open_commitments` + `personal_wa_highlights`) into `distill_day`, closes commitments ONLY when grounded in a valid `role == 'user'` turn index with completion evidence, and rejects hallucinated IDs / assistant turns.
5. `persona.py` / `reflection.py` preference reconciliation preserves manual bullets and avoids split-brain duplication.
6. `run_weekly_review` validates `supersede_candidates` via `_safe_rel_path`, rejects traversal/nonexistent paths, and never mutates `status: superseded` automatically.

### Verification Commands (Must All Pass After Final Edit)
```powershell
npm test
$env:PYTHONPATH='native/tests'; python -m unittest test_living_agent_batch5 test_living_agent_batch5_heartbeat test_living_agent_batch5_reflection test_living_agent_batch5_evolution test_heartbeat test_heartbeat_reliability test_weekly_heartbeat test_reflection test_reflection_batch2 test_evolution test_evolution_batch2 test_memory_index test_memory_graph test_frozen_files test_plugin_manifests
```
- Verify `git diff --name-only` touches 0 frozen files and `package.json` is untouched.
- Reconcile `PROJECT_CONTEXT.md` (keeping <=5 checkpoints), commit task-owned paths, and push `main`.
