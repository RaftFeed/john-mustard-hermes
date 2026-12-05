# AI Developer Guidelines - John Mustard Hermes

Read `AGENTS.md`, `FEATURES.md`, and `PROJECT_CONTEXT.md` before making changes.

## 1. Core Contracts

1. **Zero npm dependencies (ADR 001):**
   - Never add packages to `package.json` (`node_modules/` stays empty). Use Node.js 22+ built-ins (`node:sqlite`, `node:http`, `node:crypto`, `node:test`, native `fetch`).
2. **Active Production Runtime (`native/`):**
   - Business logic, hooks, cron workflows, and Living Agent loops live in `native/plugins/john/`, `native/plugins/john_hour/`, `native/personal_wa/`, and `native/scripts/`.
   - `src/` contains only the SQLite/logbook/dashboard layer still used by `native/scripts/john_dashboard.mjs` (`john-dashboard.service` on port 4600) and legacy DB compatibility fixtures. Never copy legacy formatting into `native/`.
3. **Frozen Files & Locked Behavior (`native/plugins/john/frozen.py`):**
   - `PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, and `quick_lists.py` must not be modified without explicit owner approval.
   - Check `git log -n 5 -p <file>` before altering any existing output format or scheduler behavior.
4. **Database & Safety:**
   - Use parameterized queries (`?` placeholders), atomic writes (`.new` + `replace`) with `exclusive_lock` where shared, and `busy_timeout` on SQLite WAL connections.

## 2. Verification Before Push

Run locally before committing:
```bash
npm test
```
Plus affected `native/tests/` Python modules (never weaken or delete existing test assertions). Production pushes to `main` must pass the VPS forced-command test gate (500+ native tests with `HERMES_SOURCE`).
