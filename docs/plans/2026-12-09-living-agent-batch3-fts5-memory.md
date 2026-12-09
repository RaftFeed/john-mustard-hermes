# Living Agent Batch 3: Layer 3 SQLite FTS5/BM25, `john_memory` & Temporal Lint

**Goal:** Upgrade John Mustard's Layer 3 memory (`knowledge/`) into a Hybrid 3-Tier architecture: Plain Markdown (Obsidian-compatible) as the human-auditable Source of Truth + a derived, disposable SQLite FTS5/BM25 index (`.memory_index.sqlite`) + on-demand `john_memory` (`search` / `peek` / `reindex` / `lint`) + lightweight temporal frontmatter (`status: active | superseded | archived`, `updated_at`, `superseded_by`) wired into nightly reflection and Sunday weekly review.

---

## 0. Prerequisite Check & Hard Repository Constraints

> **Read before touching any file:**
> 1. **Branch / Batch 2 state check:** Batch 1 (`0bc0de8` / `0bf9434`) is already deployed. Batch 2 (`docs/plans/2026-12-09-living-agent-batch2.md`) may have uncommitted edits in the working tree (`evolution.py`, `heartbeat.py`, `inbound.py`, `learning.py`, `personal_wa_triage.py`, `reflection.py`, `schemas.py`, and Batch 2 test files). **Verify `git status -sb` first:** confirm Batch 2 is committed/clean (or coordinate on the intended branch) before starting Batch 3, and **never overwrite, revert, or drop Batch 1/2 work**.
> 2. **Required reading:** `AGENTS.md`, `docs/AI_RULES.md`, `FEATURES.md`, `PROJECT_CONTEXT.md`.
> 3. **History check before edits:** Run `git log -n 5 -p -- <file>` before altering any existing module's behavior or output format.
> 4. **Zero npm dependencies (ADR 001):** Node `package.json` stays dependency-free. Python uses **stdlib only** (`sqlite3` with FTS5 — verified available in local runtime SQLite `3.49.1`, `pathlib`, `re`, `os`, `json`, `datetime`).
> 5. **Active runtime = `native/`:** Never copy legacy `src/` behavior into `native/`.
> 6. **Frozen Core Wall (`native/plugins/john/frozen.py`):** **NEVER** modify `PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, or `quick_lists.py`.
> 7. **Test integrity:** Never weaken, delete, or rewrite existing test assertions. Never run tests against live `HERMES_HOME`, live `bot.db`, or live `knowledge/` — always use `TemporaryDirectory` / isolated fixtures.

---

## 1. Architecture & Design Rationale

1. **Markdown = Source of Truth (Obsidian-compatible):**
   - Everything readable/editable by humans stays plain `.md` under `knowledge/` (`people/`, `facts/`, `world/`, `learned/`, `episodes/`, `chats/`, `personal_chats/`, `tools/`).
   - If the owner later syncs `knowledge/` to Obsidian via Git or Syncthing over Tailscale, manual edits are picked up automatically on the next query via `(mtime_ns, size)` freshness diffing.
2. **SQLite FTS5/BM25 = Derived, Disposable Index (`knowledge/.memory_index.sqlite`):**
   - Stored inside `knowledge/` as a dotfile (`chmod 0o600`, WAL mode, `busy_timeout=5000`, `exclusive_lock` during writes).
   - **Never authoritative, never committed to Git:** if missing or corrupted (`sqlite3.DatabaseError`), delete and rebuild deterministically from disk `.md` files.
   - Replaces naive alphabetical directory scanning (`sorted(directory.iterdir())`) in `knowledge.py` when `topic_hints` are present, while keeping zero-LLM sub-5ms retrieval.
3. **Two-Step Surgical Recall (`search` -> `peek`):**
   - Rather than dumping 3,000-char notes into context, `john_memory(action='search')` returns compact BM25-ranked metadata + `<=180`-char snippets; `john_memory(action='peek')` reads one validated note centered around the query match (`max_chars` bounded).
4. **Lightweight Temporal Hygiene (Zep-lite without Neo4j):**
   - Optional YAML frontmatter (`status: active | superseded | archived`, `updated_at`, `superseded_by`, `title`) lets outdated facts be marked `superseded` instead of deleted, automatically hiding stale entries from default recall while keeping audit history.

---

## 2. Component 1 — `native/plugins/john/memory_index.py` (New Module)

Create `native/plugins/john/memory_index.py` using Python stdlib only.

### 2.1 Constants & Paths
- `INDEX_FILENAME = '.memory_index.sqlite'`
- `LOCK_FILENAME = '.memory_index.lock'`
- `INDEXABLE_FOLDERS = frozenset({'people', 'facts', 'world', 'learned', 'episodes', 'chats', 'personal_chats', 'tools'})`
- `VALID_STATUSES = frozenset({'active', 'superseded', 'archived'})`
- `WIB = timezone(timedelta(hours=7))`
- Re-use `default_knowledge_root` from `.knowledge` and `exclusive_lock` from `.locks`, plus `frozen.check_write_allowed` from `. import frozen`.

### 2.2 SQLite Schema
```sql
CREATE TABLE IF NOT EXISTS docs (
    path TEXT PRIMARY KEY,
    folder TEXT NOT NULL,
    chat_key TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    updated_at TEXT NOT NULL DEFAULT '',
    superseded_by TEXT NOT NULL DEFAULT '',
    mtime_ns INTEGER NOT NULL,
    size INTEGER NOT NULL,
    preview TEXT NOT NULL DEFAULT ''
);

CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
    path UNINDEXED,
    folder UNINDEXED,
    title,
    body,
    stems,
    tokenize='unicode61 remove_diacritics 2'
);
```
- Enforce `PRAGMA journal_mode=WAL;`, `PRAGMA busy_timeout=5000;` on connections; `chmod 0o600` on `.memory_index.sqlite` after creation.
- **Corruption self-healing:** If opening or querying raises `sqlite3.DatabaseError`, close, unlink `.memory_index.sqlite*` (including `-wal`/`-shm`), and rebuild from scratch once.

### 2.3 Pure-Stdlib YAML Frontmatter Parser & Serializer
- `parse_frontmatter(text) -> tuple[dict, str]`:
  - Only parse leading `---` block (`text.startswith('---\n')` or `'---\r\n'` with closing `\n---`).
  - Parse flat `key: value` string lines safely (strip matching single/double quotes, ignore comments/blank lines).
  - Normalize `status` (lowercased; fallback to `'active'` if missing or not in `VALID_STATUSES`).
  - Extract `title` from frontmatter `title`, else first `# Heading` in body, else filename stem.
  - Return `(meta_dict, stripped_body)`.
- `render_frontmatter(meta, body) -> str`:
  - Preserves existing frontmatter keys while updating/inserting `status`, `updated_at`, `superseded_by` cleanly, then re-attaches `body` untouched.

### 2.4 Indonesian Stemmer & Safe FTS5 Query Builder
- `normalize_stem_tokens(text) -> str`:
  - Extract alphanumeric tokens (`[A-Za-z0-9_]{2,}`), lowercase, and mirror `knowledge.py`'s suffix rule by emitting base stems when tokens match `^([a-z0-9_]{3,})-?(?:nya|ku|mu)$` (e.g. `jadwalnya` -> indexes both `jadwalnya` and `jadwal`).
  - Deduplicate tokens preserving order (bounded safely, e.g., first 500 unique stems per file) to populate `docs_fts.stems`.
- `_build_fts_query(query) -> str`:
  - **CRITICAL:** Never pass raw user strings straight into FTS5 `MATCH` (punctuation like `C++`, `foo:bar`, unmatched `"`, `-`, `*`, `AND`/`OR`/`NOT` operators crash FTS5 with `OperationalError`).
  - Tokenize `[A-Za-z0-9_]+`, expand Indonesian suffix stems (`jadwalnya` -> `("jadwalnya" OR "jadwal")`), quote every token as `"tok"`, and join distinct clauses with `OR` (or `AND` when `<=3` clean tokens with fallback to `OR` if 0 hits). Return `''` if no valid tokens exist.

### 2.5 Safe Path Guard
- `_safe_rel_path(knowledge_root, rel_path) -> tuple[Path, Path, str]`:
  - Reject empty paths, backslashes normalized to `/`, leading `/`, `..` segments, any dotfile/dotdir component (`part.startswith('.')`), non-`.md` suffix, and symlinks (`is_symlink()` or `resolved` outside `knowledge_root.resolve()`).
  - Return `(resolved_root, resolved_target, posix_rel_path)`.

### 2.6 Core Public Functions
1. **`ensure_index_fresh(knowledge_root, *, force=False) -> dict`**
   - Acquires `exclusive_lock(root / LOCK_FILENAME)`.
   - Walks `INDEXABLE_FOLDERS` under `root`:
     - Skips symlinks, non-`.md` files, dotfiles, `.gitkeep`.
     - Computes `rel_path` (POSIX), `folder = parts[0]`, `chat_key = parts[1]` when `folder in {'chats', 'personal_chats'}` and `len(parts) == 3`, else `''`.
     - Reads `stat().st_mtime_ns` and `stat().st_size`.
   - Compares against `docs` table:
     - Deletes missing files from `docs` and `docs_fts`.
     - Inserts/updates only changed `(mtime_ns, size)` files (or all if `force=True`).
   - Returns `{'indexed': N, 'updated': U, 'removed': R, 'total': T}`.
2. **`search_memory(knowledge_root, query, *, folders=None, chat_key=None, limit=8, include_superseded=False) -> list[dict]`**
   - Calls `ensure_index_fresh(knowledge_root)`.
   - Validates `folders` against `INDEXABLE_FOLDERS` (if provided).
   - Queries `docs_fts` joined with `docs` using `bm25(docs_fts, 2.0, 1.0, 0.8)` (title weighted highest, then body, then stems) and `snippet(docs_fts, 3, '[', ']', '...', 24)`.
   - Filters:
     - `status = 'active'` unless `include_superseded=True`.
     - `folder IN (...)` when `folders` is set.
     - `chat_key = ?` when `chat_key` is set.
   - Returns compact dicts (`<=180`-char `snippet`):
     `{'path', 'folder', 'title', 'status', 'updated_at', 'score', 'snippet'}`.
3. **`peek_memory(knowledge_root, rel_path, *, query='', max_chars=1200) -> dict`**
   - Validates path with `_safe_rel_path`. Raises `LookupError` if file does not exist.
   - Clamps `max_chars` to `[200, 3000]`.
   - Parses frontmatter (`meta, body`), extracts query-centered excerpt when `query` is provided (matching `_topic_excerpt` semantics), else leading `max_chars`.
   - Returns `{'path', 'title', 'status', 'updated_at', 'superseded_by', 'truncated', 'total_chars', 'content'}`.
4. **`mark_superseded(knowledge_root, rel_path, *, superseded_by='') -> dict`**
   - Validates path via `_safe_rel_path` and checks `frozen.check_write_allowed(str(target))`.
   - Locks `.{name}.lock` (or index lock), reads file, updates frontmatter (`status: superseded`, `updated_at: YYYY-MM-DD HH:MM WIB`, optional `superseded_by`), writes atomically (`tmp.replace(target)`), refreshes index.
   - Never deletes body content.
5. **`lint_memory(knowledge_root) -> dict`**
   - Pure deterministic zero-LLM check across `INDEXABLE_FOLDERS`:
     - **Broken `[[wikilinks]]`:** extracts `[[target]]` / `[[target|alias]]` (ignoring code blocks) and checks against known file stems/paths (case-insensitive); reports up to 15 broken links.
     - **Duplicate stems/titles:** detects duplicate normalized stems/headings across `facts/` and `people/`.
     - **Oversized bullet files:** files in `learned/`, `preferences/`, `world/` with `>25` `- [` bullets.
     - **Status counts:** counts of `active`, `superseded`, `archived` docs.
     - **Stale/unlinked check:** files in `facts/`/`world/`/`people/` missing `updated_at` or very old (optional informational count, bounded).
   - Returns a compact dict safe to embed in nightly reflection & weekly review payloads.
6. **`execute_memory(name, args, *, caller, read_config) -> dict`**
   - Enforces `caller.require_owner()` and `if caller.chat_id.endswith('@g.us'): raise PermissionError('john_memory hanya tersedia di DM owner.')`.
   - Resolves `knowledge_root = Path(read_config('JOHN_KNOWLEDGE_ROOT', '') or '') or default_knowledge_root(__file__)`.
   - Dispatches `action`:
     - `'search'`: requires non-empty `query`; passes `folders`, `limit` (default `8`), `include_superseded` (default `False`).
     - `'peek'`: requires `path`; passes `query`, `max_chars` (default `1200`).
     - `'reindex'`: calls `ensure_index_fresh(kroot, force=True)`.
     - `'lint'`: calls `lint_memory(kroot)`.

---

## 3. Component 2 — Upgrade `native/plugins/john/knowledge.py`

1. **Inspect history first:** Run `git log -n 5 -p -- native/plugins/john/knowledge.py`.
2. **Exclude `superseded` / `archived` notes from active injection:**
   - Add small helper `_is_active_markdown(content)` (checks leading YAML frontmatter `status:`; returns `False` for `superseded` or `archived`, `True` otherwise) so even without SQLite, frontmatter status is respected.
   - Skip `superseded`/`archived` files in `_daily_candidates` and on-demand `facts/`/`world/`/`learned/`/`people/` scans (note: always-loaded `learned/{sender}_corrections.md` and `preferences/{sender}_comm.md` remain active unless explicitly marked superseded).
3. **BM25-ranked retrieval when `hints` are non-empty:**
   - Build query string from `hints` (`' '.join(hints)`).
   - Call `search_memory` per allowed scope:
     - **Episodes (`include_episodes=True`):** search `folders=('episodes',)` with `limit=14`, read top matches (filling `MAX_EPISODE_CHARS`, falling back to latest-2 if <2 matched).
     - **Current chat summaries (`include_chat_summaries=True` and `chat_id`):** search `folders=('chats',)` with `chat_key=safe_chat_key(chat_id)` — **CRITICAL PRIVACY INVARIANT:** never omit `chat_key` here!
     - **Cross-chat archive (`include_episodes=True` and `hints`):** search `folders=('chats',)` without `chat_key` (owner-DM only, as gated by `include_episodes`).
     - **Personal WA summaries (`include_personal_chats=True`):** search `folders=('personal_chats',)` (owner-DM only).
     - **On-demand folders (`people/`, `facts/`, `world/`, `learned/`):** respect `include_people`, `include_facts`, `include_world` flags and rank hits by BM25 score instead of alphabetical `sorted(directory.iterdir())` so the highest-relevance note enters the `MAX_CONTEXT_CHARS = 12000` budget first!
4. **Graceful fallback:**
   - Wrap `memory_index` calls in `try/except Exception:` falling back to the existing `_keyword_match()` / `_daily_candidates()` file scan so a transient filesystem/SQLite issue never breaks a WhatsApp turn.
5. **Preserve Batch 1 invariants unchanged:**
   - `MAX_CONTEXT_CHARS = 12000`, `MAX_CORRECTION_CHARS = 600`, `RECENT_EPISODES_LIMIT = 2` (no-hints continuity), `ARCHIVE_DAYS_LIMIT = 14`, `STOP_WORDS`, `extract_topic_hints(text, limit=10)`, `_word_boundary_pattern`.

---

## 4. Component 3 — Tool Wiring, Manifest, `.gitignore` & Inventory

1. **`native/plugins/john/schemas.py`:**
   - Append `john_memory` schema to `SCHEMAS`:
     - Actions: `['search', 'peek', 'reindex', 'lint']`
     - Description: instruct model to call `search` first (compact snippets) and `peek` only on promising paths; owner-DM-only; never invent paths.
     - Properties:
       - `query`: `STRING`
       - `path`: `STRING`
       - `folders`: `{'type': 'array', 'items': {'type': 'string', 'enum': ['people', 'facts', 'world', 'learned', 'episodes', 'chats', 'personal_chats', 'tools']}}`
       - `limit`: `{'type': 'integer', 'minimum': 1, 'maximum': 20}`
       - `max_chars`: `{'type': 'integer', 'minimum': 200, 'maximum': 3000}`
       - `include_superseded`: `{'type': 'boolean'}`
2. **`native/plugins/john/tools.py`:**
   - Run `git log -n 5 -p -- native/plugins/john/tools.py` first.
   - Add `'john_memory'` to the owner-only set at `tools.py:40` (`{'john_contacts', 'john_vault', 'john_runtime', 'john_heartbeat', 'john_reflection', 'john_evolve', 'john_personal_wa', 'john_memory'}`).
   - Add `if name == 'john_memory':` dispatch branch (alongside `john_evolve` / `john_reflection`) calling `from .memory_index import execute_memory`.
3. **`native/plugins/john/plugin.yaml`:**
   - Add `- john_memory` under `provides_tools`. (Verify `test_plugin_manifests.py` passes!)
4. **`knowledge/tools/inventory.md`:**
   - Add bullet: `- \`john_memory\` — Pencarian BM25/FTS5, baca selektif (\`peek\`), \`reindex\`, dan audit kesehatan (\`lint\`) memori Layer 3 (khusus owner DM)`
5. **`.gitignore`:**
   - Confirm `*.sqlite` covers `knowledge/.memory_index.sqlite`, and explicitly add `knowledge/.memory_index.sqlite*` (so `-wal` and `-shm` sidecar files are also ignored by Git).

---

## 5. Component 4 — Reflection & Weekly Review Integration (`reflection.py` & `evolution.py`)

1. **Inspect history first:** Run `git log -n 5 -p -- native/plugins/john/reflection.py native/plugins/john/evolution.py`.
2. **`native/plugins/john/reflection.py`:**
   - At the end of `run_reflection()` (inside the lock, after all daily files/summaries/pruning complete), call `ensure_index_fresh(knowledge_root)` and `lint_memory(knowledge_root)` inside a non-fatal `try/except Exception` block.
   - Attach compact `memory_index` (`indexed`/`updated`/`removed`/`total`) and `memory_lint` (`broken_links_count`, `duplicate_stems_count`, `oversized_count`, `superseded_count`) fields to the `result` dict.
   - Ensure any dotfile/index file under `knowledge/` is ignored by `reflection.py` directory scans (already safe if checking `.glob('*.md')`, verify no `.iterdir()` assumes `.md`).
3. **`native/plugins/john/evolution.py`:**
   - In `run_weekly_review()`: include compact `memory_lint` summary from `lint_memory(root)` inside `payload_obj` **only when** issues exist (`broken_links`, `duplicate_stems`, `oversized_files`) and check `(not ... and not lint_issues)` before returning `idle` (or keep it attached when active work exists).
   - Keep `_WEEKLY_SYSTEM_PROMPT` concise and ensure existing `evolution.py` tests pass without altering assertions.

---

## 6. Component 5 — Isolated Regression Tests & Verification Gate

Create `native/tests/test_memory_index.py` (using `unittest` + `tempfile.TemporaryDirectory`, zero live paths):
1. **BM25 Ranking & Indonesian Suffixes:**
   - Create `facts/a_unrelated.md` (mentions keyword once or none) and `facts/z_jadwal_kuliah.md` (title + body mention `jadwal` multiple times). Query `'jadwalnya'` -> assert `z_jadwal_kuliah.md` ranks #1 ahead of `a_unrelated.md`, and `load_context(..., topic_hints=['jadwalnya'])` prioritizes `z_jadwal_kuliah.md` even under tight `MAX_CONTEXT_CHARS` or normal load.
2. **Incremental Freshness & Corruption Recovery:**
   - Modify a `.md` file's content + mtime -> assert `search_memory` picks up the new keyword automatically.
   - Delete a `.md` file -> assert it is purged from `docs` and `docs_fts` and no longer returned.
   - Overwrite `.memory_index.sqlite` with invalid bytes (`b'corrupt'`) -> assert `search_memory` auto-recovers and returns valid results.
3. **Temporal Frontmatter (`status: superseded`):**
   - `facts/old_address.md` with `status: superseded` + `superseded_by: facts/new_address.md` -> excluded from `search_memory(..., include_superseded=False)` and `load_context`, included when `include_superseded=True`.
   - `mark_superseded()` updates frontmatter atomically without deleting body text, and rejects frozen targets via `frozen.check_write_allowed()`.
4. **Security & Privacy Isolation:**
   - `peek_memory` rejects `../secret.md`, `/etc/passwd`, `.memory_index.sqlite`, non-`.md`, and symlinks pointing outside `knowledge_root`.
   - `execute_memory` rejects group chat (`@g.us`) and non-owner DM with `PermissionError`.
   - `load_context(..., chat_id='groupA@g.us', include_people=False, include_facts=False, include_world=False, include_episodes=False, include_chat_summaries=True)` returns ONLY `chats/groupA_g_us/` and NEVER leaks `people/`, `facts/`, `episodes/`, `personal_chats/`, or `chats/groupB_g_us/`.
5. **Safe FTS5 Query Escaping:**
   - Queries like `C++ "unclosed quote foo:bar OR (test)` do not raise `sqlite3.OperationalError`.
6. **Lint & Reflection/Weekly Integration:**
   - `lint_memory` catches broken `[[missing-note]]` links, duplicate stems across folders, and `>25`-bullet files.
   - `run_reflection` returns `memory_index` and `memory_lint` telemetry without failing when KB has lint warnings.

### Verification Commands (Must All Pass After Final Edit)
```powershell
npm test
python -m unittest native/tests/test_memory_index.py native/tests/test_knowledge_retrieval.py native/tests/test_plugin_manifests.py native/tests/test_frozen_files.py native/tests/test_reflection.py native/tests/test_evolution.py
```
Plus:
- Run all standalone non-`HERMES_SOURCE` Python test modules under `native/tests/` to ensure zero regressions.
- Verify `git diff --name-only` contains **zero** frozen files (`PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, `quick_lists.py`) and zero edits to existing test assertions.
- Reconcile `PROJECT_CONTEXT.md` (respecting the max-5-checkpoints cap) before committing task-owned paths and pushing `main`.

## Implementation notes

- Batch 2 is committed/deployed as `6f704b3`; its behavior and existing assertions are preserved.
- BM25 uses five positional weights `(0, 0, 2, 1, 0.8)`, including the unindexed columns. Cache recovery distinguishes genuine corruption/partial schema from busy/locked or read-only failures. Cache files are private before any content is written.
- Recall shares one freshness walk across scoped queries per turn. Measured warm public search over 100 synthetic notes on Windows improved from 62.56 ms to 7.70 ms median; the stated sub-5-ms target is not achieved on this machine and is not claimed.
- Temporal metadata survives daily/weekly regeneration. Inactive weekly notes also stay out of Monday delivery. Lint handles nested code fences; the fallback parser respects duplicate, escaped and indented status fields.
- The three new regression suites are included in the explicit GitHub CI module list. Full pinned-Hermes tests remain the official VPS deployment gate; local checks use disposable profiles and no live data.
- Verification: standalone sweep ran 374 tests (`OK`, 19 OS/upstream skips); two native-video cases and 31 dependent modules need pinned Hermes. Independent review reran all 40 new regressions (`OK`, one POSIX-only skip). `npm test`: 31 passed/1 skipped. Existing assertions and frozen files are unchanged.
