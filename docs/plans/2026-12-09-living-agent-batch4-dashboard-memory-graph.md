# Living Agent Batch 4: Obsidian-Style Memory Graph & Explorer in John Dashboard

**Goal:** Add an interactive, Obsidian-style Layer 3 Knowledge Explorer & Graph view (`Graf Memori`) inside John Mustard's authenticated `/dashboard` website — allowing the owner to visually browse `knowledge/` notes, inspect `[[wikilink]]` & `supersedes` relationships, search with FTS5/BM25, view backlinks, safely read/edit Markdown, and mark stale notes as `superseded` directly from the browser.

---

## 0. Prerequisites & Hard Constraints

> **Read before touching any file:**
> 1. **Dependency on Batch 3:** `docs/plans/2026-12-09-living-agent-batch3-fts5-memory.md` (`native/plugins/john/memory_index.py`, `.memory_index.sqlite`, `parse_frontmatter`, `_safe_rel_path`, `ensure_index_fresh`, `search_memory`, `mark_superseded`, `lint_memory`) **MUST** be implemented and verified before starting Batch 4.
> 2. **History check first:** Run `git log -n 5 -p -- <file>` before editing `memory_index.py`, `dashboard_native.py`, `john_dashboard.mjs`, `src/dashboard/index.js`, `dashboard/app.js`, or `dashboard/style.css`.
> 3. **Zero npm dependencies & Zero CDN (ADR 001 + Strict CSP):**
>    - Keep `package.json` dependency-free.
>    - `src/dashboard/index.js:30` enforces `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`. Use vanilla ES modules + pure HTML5 `<canvas>` only; no external libraries, inline `<script>`, or inline `style=` that violates CSP.
> 4. **Frozen Core Wall (`native/plugins/john/frozen.py`):** **NEVER** modify `PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, or `quick_lists.py`.
> 5. **Auth & Privacy Boundary:** Dashboard is strictly owner-only (password cookie or Cloudflare Access + CSRF + `sameOrigin` check in `src/dashboard/index.js:41-50`). Never expose `knowledge/` routes without authentication, and never leak host paths or stack traces in HTTP error bodies.
> 6. **Visual System:** Match John's monochrome dark UI (`#000` paper, `#121212` surface, `#080808` inset, `#fff` ink, `#a6a6a6` muted, `#303030` borders, `John Narrow` / `DM Sans` / `Consolas`, `prefers-reduced-motion` support).
> 7. **Test integrity:** Never weaken existing assertions; never run tests against live `HERMES_HOME`, live `bot.db`, or live `knowledge/`.

---

## 1. Component 1 — Graph, Backlink & Safe Note Edit Helpers (`native/plugins/john/memory_index.py`)

Extend `native/plugins/john/memory_index.py` (created in Batch 3) with three read/write helpers:

### 1.1 `build_memory_graph(knowledge_root, *, include_superseded=False, max_nodes=400) -> dict`
- Calls `ensure_index_fresh(knowledge_root)`.
- Queries `docs` (`path`, `folder`, `chat_key`, `title`, `status`, `updated_at`, `superseded_by`) ordered by `updated_at DESC, mtime_ns DESC`.
  - If `not include_superseded`, filter `status = 'active'`.
  - Cap at `max_nodes` (default `400`) so graph JSON stays compact and well below `john_dashboard.mjs:19`'s `1,500,000`-byte child stdout cap.
- Builds lookup maps (`stem -> [rel_path]`, `rel_path_lower -> rel_path`) to resolve `[[wikilink]]` targets deterministically (stripping fenced/inline code blocks first, supporting `[[target|alias]]`).
- Emits:
  - `nodes`: `[{ id: path, folder, chat_key, title, status, updated_at, degree }]`
  - `edges`: `[{ source, target, kind }]` where `kind` is `'wikilink'` or `'supersedes'` (deduplicated, both endpoints present in `nodes` set; self-loops ignored).
  - `folders`: dict `{ folder_name: count }` across indexed docs.
  - `lint`: compact summary from `lint_memory(knowledge_root)` (`broken_links_count`, `duplicate_stems_count`, `oversized_count`, `superseded_count`).
  - `total_docs`: total count before `max_nodes` cap.

### 1.2 `read_note_with_backlinks(knowledge_root, rel_path) -> dict`
- Validates `rel_path` via `_safe_rel_path(knowledge_root, rel_path)` (rejects `..`, absolute paths, dotfiles, non-`.md`, symlinks escaping root). Raises `LookupError` if missing.
- Reads UTF-8 text (cap raw view at `50000` chars matching `dashboard_native.py:27`, include `truncated: bool`), computes `revision = sha256(raw_text)`.
- Parses frontmatter (`parse_frontmatter`), extracts `outgoing_links`: `[{ label, target_path, exists }]`.
- Scans active indexed files (or caches wikilink index) to build `backlinks`: `[{ path, title, folder, snippet }]` for every other note whose body links to this note's `path`, `stem`, or `title`.
- Indicates `editable: bool` (`folder in {'people', 'facts', 'world', 'learned', 'preferences', 'episodes'}`; keep `chats`, `personal_chats`, and `tools` read-only in UI so raw chat/WA logs and tool inventory cannot be accidentally mangled from browser).

### 1.3 `save_note_content(knowledge_root, rel_path, content, *, expected_revision='') -> dict`
- Validates `_safe_rel_path`, `frozen.check_write_allowed(str(target))`, and checks `folder in {'people', 'facts', 'world', 'learned', 'preferences', 'episodes'}` (raise `PermissionError` otherwise).
- Validates `isinstance(content, str)` and `len(content.encode('utf-8')) <= 50000`.
- Acquires `exclusive_lock` on `.{name}.lock`:
  - Reads existing content and checks `expected_revision`; if non-empty and mismatched with current `sha256`, raise `ValueError('REVISION_CONFLICT')`.
  - Writes atomically (`tmp.replace(target)`), calls `ensure_index_fresh(knowledge_root)`, and returns `read_note_with_backlinks(knowledge_root, rel_path)`.

---

## 2. Component 2 — Authenticated Dashboard Bridge (`dashboard_native.py`, `john_dashboard.mjs`, `src/dashboard/index.js`)

### 2.1 Respect the 2-Segment Route Limit (`src/dashboard/index.js:39-40`)
`src/dashboard/index.js` splits `/dashboard/api/<resource>/<id>` and returns `404` if `parts.length > 2`. Therefore, keep all memory endpoints strictly 2-segment (`/dashboard/api/memory/<subroute>`):

| HTTP Method & Path | `nativeAdapter` -> `dashboard_native.py` action | Notes |
|---|---|---|
| `GET /dashboard/api/memory/graph?include_superseded=0\|1` | `memory_graph` | Returns `{ nodes, edges, folders, lint, total_docs }` |
| `GET /dashboard/api/memory/search?q=...&folders=...&limit=...&include_superseded=0\|1` | `memory_search` | Uses FTS5 `search_memory` |
| `GET /dashboard/api/memory/note?path=...` | `memory_note` | `path` passed as query param so slashes in `facts/jadwal.md` never break `parts.length <= 2` |
| `PUT /dashboard/api/memory/note` | `memory_save` | Body `{ path, content, revision }`; CSRF + `sameOrigin` + `application/json` enforced |
| `POST /dashboard/api/memory/supersede` | `memory_supersede` | Body `{ path, superseded_by }`; calls `mark_superseded` |
| `POST /dashboard/api/memory/reindex` | `memory_reindex` | Body `{}`; calls `ensure_index_fresh(..., force=True)` |

### 2.2 Exact File Edits
1. **`src/dashboard/index.js`:**
   - Add `"/memory-graph.js": ["memory-graph.js", "text/javascript"]` to `files` map (`src/dashboard/index.js:9-16`).
   - Add `memory: ["POST", "PUT"]` to `allowed` (`src/dashboard/index.js:48`).
2. **`native/scripts/john_dashboard.mjs`:**
   - Update `runNative()` (`john_dashboard.mjs:13-25`) slightly so structured error codes from `dashboard_native.py` (`error_status`, `error_message` — never stack traces or file paths) map cleanly to `new DashboardError(message, status)` (e.g. `409` on `REVISION_CONFLICT`, `404` on `LookupError`, `403` on `PermissionError`, `400` on `ValueError`), preserving the existing `503` fallback for unexpected crashes/timeouts.
   - Extend `createNativeAdapter` (`john_dashboard.mjs:27-66`) with `if (resource === 'memory')`:
     - Validate `(method, id)` against the 6 allowed subroutes above (`id` is `'graph' | 'search' | 'note' | 'supersede' | 'reindex'`; unknown subroute throws `DashboardError('Endpoint memori tidak ditemukan.', 404)`).
     - Forward clean payload to `runNative(nativeRoot, ...)`.
3. **`native/scripts/dashboard_native.py`:**
   - Resolve `knowledge_root`:
     ```python
     def _resolve_knowledge_root(home):
         from agent.secret_scope import get_secret
         from john.knowledge import default_knowledge_root
         configured = (get_secret('JOHN_KNOWLEDGE_ROOT', '') or '').strip()
         if configured:
             return Path(configured)
         if home.name == 'owner' and home.parent.name == 'profiles':
             candidate = home.parents[2] / 'knowledge'
             if candidate.is_dir():
                 return candidate
         return default_knowledge_root(__file__)
     ```
   - Handle `memory_graph`, `memory_search`, `memory_note`, `memory_save`, `memory_supersede`, `memory_reindex` inside `main(payload, home)`.
   - Return structured sanitized `error_status` / `error_message` on expected `LookupError` (`404`), `PermissionError` (`403`), and `ValueError` (`409` if `'REVISION_CONFLICT'` else `400`) without echoing internal filesystem paths.

---

## 3. Component 3 — Monochrome Obsidian-Style Frontend (`dashboard/memory-graph.js`, `dashboard/app.js`, `dashboard/style.css`)

### 3.1 `dashboard/memory-graph.js` (Pure HTML5 `<canvas>` Force Graph, Zero Dependencies)
Export `createMemoryGraph(canvas, options)` (~180–250 lines vanilla JS):
- **Physics & Layout:**
  - Deterministic initial ring/cluster placement seeded by node `id` + `folder` (no jumpiness on reload).
  - Lightweight 2D force simulation: repulsion (`O(N^2)` bounded safely by `N <= 400`), edge spring attraction, gentle center gravity, velocity damping (`0.85`).
  - Auto-pause `requestAnimationFrame` when max node velocity falls below `0.05` (0% idle CPU); wake on drag/zoom/data update.
  - **`prefers-reduced-motion: reduce`:** run ~120 synchronous simulation ticks upfront and render a crisp static graph with zero animation loop.
- **Interactions:**
  - Click node -> calls `onSelect(node.id)` and highlights 1-hop neighborhood.
  - Drag node -> pins node temporarily and updates connected edges live.
  - Drag empty canvas -> pan; wheel -> zoom centered at pointer; `+` / `-` / `Reset` buttons for accessibility.
  - Hover -> highlights node + neighbors, dims unrelated nodes/edges, shows floating tooltip (`title` + `folder` + `status`).
  - Client-side `Group by folder` toggle -> renders subtle dashed cluster rings / virtual folder hub spokes without bloating backend JSON.
  - `searchMatches` Set -> highlights FTS5 search hits in bright `#fff` double-ring outline.
- **Monochrome Visual Spec (matching `dashboard/style.css`):**
  - Canvas bg `#080808`; active/selected node `#fff` fill + `#000` stroke; normal node `#d4d4d4`; `superseded` node `#666` dashed stroke; edges `#303030` (`#fff` when connected to hovered/selected node); labels in `DM Sans` rendered only when zoomed in, hovered, selected, or high-degree to avoid clutter.

### 3.2 Safe Markdown Renderer (Anti-XSS — Mandatory)
- `chats/` and `personal_chats/` store untrusted WhatsApp messages. **NEVER** pass note Markdown or HTML through `innerHTML`.
- Build a small `renderSafeMarkdown(container, markdownText, outgoingLinks, onOpenLink)` helper using `document.createElement` + `textContent`:
  - Supports `#` / `##` / `###` headings, `- ` / `* ` lists, fenced code blocks (`` ``` ``), inline `` `code` ``, `*bold*` / `**bold**`, `_italic_`, `https?://` links (`target="_blank" rel="noopener noreferrer"`), and `[[wikilink]]` buttons:
    - Existing targets -> solid button calling `onOpenLink(targetPath)`.
    - Broken targets -> dashed muted pill (`title="Link belum ada"`).

### 3.3 Integration in `dashboard/app.js` & `dashboard/style.css`
- **Navigation placement (`dashboard/app.js:59, 93, 94, 138, 188`):**
  - Extend `Knowledge` tabs at line `138` from `[['notes','Catatan'],['vault','Dokumen vault'],['vault-archive','Arsip dokumen']]` to:
    `[['notes','Catatan'],['vault','Dokumen vault'],['vault-archive','Arsip dokumen'],['memory-graph','Graf Memori']]`
  - Update `load()` / `render()` for `state.page === 'knowledge' && state.tab === 'memory-graph'`:
    - Hide irrelevant `.scope-filter` and `+ Catatan` button (`app.js:93-94`) when `state.tab === 'memory-graph'`.
    - Fetch `GET /dashboard/api/memory/graph` (and handle Demo mode gracefully when endpoint returns 404/unavailable by showing a clean `empty('Graf Memori hanya aktif di mode native', ...)` card).
    - Wire live FTS5 search (`GET /dashboard/api/memory/search?q=...`) debounced ~220ms instead of client-only table filtering when on `memory-graph`.
- **3-Pane Layout (`.memory-grid` in `dashboard/style.css`):**
  - **Left Pane (Navigator):** FTS5 search input, folder filter pills (`Semua`, `people`, `facts`, `world`, `learned`, `episodes`, `chats`, `personal_chats`), `Tampilkan superseded` checkbox, lint status pill (`broken links` / `oversized` summary), and scrollable note list.
  - **Center Pane (Graph Canvas):** toolbar (`Group folder`, `Zoom +`, `Zoom -`, `Reset`, `Reindex`) + `<canvas>` + legend (`Active`, `Superseded`, `Dipilih`).
  - **Right Pane (Note Reader / Editor & Backlinks):** note header (`title`, `folder`, `status` badge, `updated_at`), action buttons (`Edit` when `editable`, `Tandai Superseded` with confirm dialog), safe Markdown viewer OR `<textarea class="code-editor">` editor with `Simpan` (sending `X-CSRF-Token` + `revision` for 409 conflict safety), and `Backlinks (N)` clickable list at the bottom.
  - **Responsive (`<=1150px` & `<=720px`):** stack panes cleanly or provide compact pane switcher (`Daftar` / `Graf` / `Catatan`) so phone viewports remain usable without horizontal overflow.

---

## 4. Component 4 — Tests & Verification Gate

### 4.1 New Python Tests (`native/tests/test_memory_graph.py`)
Using `unittest` + `tempfile.TemporaryDirectory`:
1. `build_memory_graph` extracts `[[wikilinks]]` (and `[[target|alias]]`), ignores links inside ```` ``` ```` code fences, adds `supersedes` edges, excludes `superseded` by default, includes them with `include_superseded=True`, and respects `max_nodes`.
2. `read_note_with_backlinks` accurately resolves incoming backlinks from other notes, flags broken outgoing links (`exists=False`), sets `editable=False` for `chats/`/`personal_chats/`/`tools/`, and blocks `../`, dotfiles, and symlinks outside root.
3. `save_note_content` writes atomically, updates FTS5 index immediately, raises `ValueError('REVISION_CONFLICT')` on stale `expected_revision`, and rejects frozen targets / read-only folders (`chats/`).

### 4.2 New Node Tests (`tests/dashboard-memory-graph.test.js`)
Using `node:test` + `createDashboard` with a mocked `nativeAdapter`:
1. `GET /dashboard/api/memory/graph`, `/search`, `/note` return `401` when unauthenticated and `200` when authenticated as owner.
2. `PUT /dashboard/api/memory/note` and `POST /dashboard/api/memory/supersede` require valid CSRF token, matching origin, and `application/json` (`403` / `415` otherwise), and never allow `parts.length > 2` bypass.
3. `/dashboard/memory-graph.js` is served with `200`, `text/javascript`, and the strict `Content-Security-Policy` header intact.
4. `nativeAdapter` error mapping returns `409` on revision conflict without leaking filesystem paths.

### 4.3 Mandatory Verification Commands
```powershell
npm test
$env:PYTHONPATH='native/tests'; python -m unittest test_memory_graph test_memory_index test_knowledge_retrieval test_frozen_files test_plugin_manifests
```
- Verify `git diff --name-only` touches **zero** frozen files (`PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, `quick_lists.py`) and zero existing assertions are weakened.
- Reconcile `PROJECT_CONTEXT.md` (keeping at most 5 recent checkpoints), commit task-owned paths, push `main`, and verify CI + VPS deploy health.

## Implementation checkpoint - 2026-12-09

- Implemented all four components without new dependencies or CSP exceptions.
  `memory-explorer.js` owns pane/editor lifecycle; `memory-graph.js` owns Canvas
  and the DOM-only Markdown renderer. Preferences remain outside FTS and graph
  indexing; explicit links can open them and active preferences supply backlinks.
- Revision hashes use full original bytes, including CRLF. Oversized notes are
  read-only to prevent truncation loss. Graph/link/backlink response budgets fit
  the adapter's 1.5 MB stdout cap. Malformed unrelated preferences are skipped.
- Browser PUT requires a revision even though the internal save helper retains
  the planned optional parameter. Expected errors use fixed public messages.
  Root resolution uses the existing `john.knowledge.DEFAULT_ROOT` fallback;
  `default_knowledge_root(__file__)` would resolve against the script layout.
- The existing dashboard had a separate release pointer. The official deployer
  now activates an installed+active dashboard from the tested full-repository
  release, verifies loopback assets and restores the previous unit/link on error.
  New dashboard installation or service enablement is outside this change.
- Verification: npm 36 passed/1 skipped; isolated standalone sweep 393 tests
  OK/26 skipped; final affected Python suite 85 tests OK/1 skipped; Linux
  deployment/receiver suite 25 passed. Two new preference regressions were
  included in the final affected suite. Existing assertions and frozen files
  are unchanged. Full pinned-Hermes integration remains the release gate.
- Direct browser service was unavailable. A temporary, isolated Chrome fixture
  exercised desktop/mobile interactions against the real HTTP/Python bridge,
  including inert XSS payloads, read-only notes, conflict drafts, supersede,
  reindex and mount cleanup. Captured no browser errors or CSP violations.
  Production owner login/acceptance has not been performed.
- Implementation commit `25cec240473a28d074aa5f13ba025db3151feabc` was pushed
  to main. GitHub run `48307425666` passed CI, all 679 pinned-Hermes VPS tests
  and official deployment. Live readback confirmed both services active on the
  tested release; all four dashboard assets matched and retained CSP, anonymous
  memory routes returned 401, WhatsApp was connected, and the real owner helper
  returned 44 notes. Existing notes had no graph edges; no links were invented.
