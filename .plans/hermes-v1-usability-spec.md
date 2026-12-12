# Hermes v1.0 Usability Improvements & John Mustard Spec

Saved from `/interview` session (2026-12-13).

## Goals
Adopt the highest-value usability patterns from Hermes Agent v1.0 into John Mustard without breaking locked contracts (zero npm dependencies, frozen files untouched, single WhatsApp ingress/writer/scheduler, owner-authenticated dashboard).

## Scope & Phasing

### Phase 1 (Implemented Now)
1. **Dashboard UX: Split View & Simple Mode**
   - **Split View**: Right-click any sidebar navigation link (or use the topbar `Split` toggle) on desktop (`>=1100px`) to open a read-only companion pane side-by-side with the main workspace. Mobile (`<1100px`) automatically remains single-pane. Includes `Buka penuh` and `Tutup` controls; dynamic text escaped via `e()`.
   - **Simple Mode**: Toggle in topbar (`Simple`, persisted in `localStorage` under `john.dashboard.simpleMode`). Hides the `Konfigurasi` sidebar group (`prompt`, `skills`, `mcp`, `contacts`, `runtime`) and technical/infra blocks (`.tech-detail`) in `Ringkasan`. If active on a hidden config page when enabled (and not dirty), navigates to `#overview`.

2. **Dashboard Extras: Command Palette (`Ctrl+K`) & PWA**
   - **Command Palette (`Ctrl+K` / `Cmd+K`)**: Native `<dialog>` accessible via keyboard shortcut or topbar button (`Cari · Ctrl+K`). Searches across all dashboard pages, quick actions (`+ Tugas`, `+ Agenda`, `Perbarui`, `Toggle Simple Mode`, `Toggle Split View`, `Buat Backup Snapshot`), and debounced (180ms) live FTS5 `memory/search` results when query length >= 2. Keyboard navigation (`ArrowUp`, `ArrowDown`, `Enter`, `Escape`).
   - **PWA**: `dashboard/manifest.webmanifest` + `dashboard/sw.js` (static-only shell caching). Service worker strictly bypasses `/dashboard/api/*`, non-GET requests, and HTML navigations so authenticated data is never cached.

3. **Backup & Transfer v2**
   - **`native/scripts/backup.py`**: Preserves 3-arg `create_backup(database, vault, destination)` (`version: 1`). Adds optional `knowledge`, `state_dbs`, and `archive=True` (`.tar.gz` via stdlib `tarfile`), emitting `version: 2` manifest while excluding `.memory_index.sqlite*`, `.env*`, and secret/token/credential/oauth files.
   - **`native/scripts/verify_backup.py`**: Supports `version` 1 & 2, rejects excluded cache/secret paths, verifies SHA-256 + sizes + symlink/traversal safety, and runs `PRAGMA integrity_check` on `bot.db` and all `state/*.db`.
   - **`native/scripts/restore_backup.py`**: Safe restore from backup directory or `.tar.gz` with mandatory `verify_backup` pre-check, `--dry-run` default, `--apply` atomic SQLite replacement (`os.replace`), and `--force` overwrite guard.
   - **Dashboard Integration**: Owner-authenticated `GET /dashboard/api/backup` (list snapshots), `POST /dashboard/api/backup` (create & verify snapshot + `.tar.gz`), and `GET /dashboard/api/backup/<id>` (stream `.tar.gz` with `Content-Security-Policy: sandbox; default-src 'none'`), surfaced in `Pengaturan`.

### Phase 2 (Deferred to Next Batch)
4. **Local Windows Machine Bridge**
   - **Transport**: Reverse SSH tunnel from Windows to VPS (loopback-only on VPS, zero public ports).
   - **Security**: Default `ask-every-time` approval via WhatsApp owner DM or Dashboard, directory whitelist, and per-session read-only toggle.

## Constraints & Acceptance Criteria
- Zero new npm dependencies (`package.json` unchanged).
- Frozen files (`PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, `quick_lists.py`) unchanged.
- All existing `npm test` and Python unit tests pass without weakening assertions.
- New tests cover Backup v2 (creation, exclusion, tamper detection, restore dry-run/apply), PWA static serving & SW non-API caching, and `/dashboard/api/backup` auth/CSRF/CSP.
