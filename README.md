# John Mustard Hermes

Personal WhatsApp executive assistant running natively on [Hermes](native/README.md) with SQLite WAL persistence, selective Layer 3 Markdown memory (`knowledge/`), proactive cron loops, and a read-only Personal WA (#1) sidecar.

## Active Runtime Architecture

```text
WhatsApp (#2 Bot) ---> Hermes Gateway (john-native.service)
                         |- Plugins: native/plugins/john/ & native/plugins/john_hour/
                         |- SQLite WAL: bot.db (todos, notes, reminders, logbook, chat_daily_log)
                         |- Layer 3 Memory: knowledge/{people,preferences,facts,world,learned,episodes,chats,personal_chats}
                         |- Cron Loops: briefing (07:00 WIB), heartbeat, nightly reflection (23:50 WIB), weekly review

WhatsApp (#1 Owner) -> Read-only Listener (john-personal-wa.service, 127.0.0.1:3015)
                         |- Whitelisted chats only -> personal_wa.db + selective media OCR
                         |- Triage + Policy Gate + Undo -> owner DM briefing/heartbeat

Owner Dashboard ------> john-dashboard.service (127.0.0.1:4600, Cloudflare Access)
                         |- native/scripts/john_dashboard.mjs + dashboard/ + src/dashboard/
```

## Five Living Agent Layers

- **Layer 1 & 2 (Frozen core):** `native/host/PERSONALITY.md`, `native/host/SECRETARY_RULES.md`, `native/host/SOUL.md`, and deterministic formatters (`agenda.py`, `jobs.py`, `quick_lists.py`) enforced by `native/plugins/john/frozen.py`. Changes require owner approval via `john_evolve propose_core_change`.
- **Layer 3 (`knowledge/`):** Selective per-turn injection (`knowledge.py`), nightly distillation (`reflection.py`), commitment & skill draft evolution (`evolution.py`), and owner-DM-isolated WA #1 chat summaries.
- **Layer 4 & 5 (`plugins/`, `skills/`, `native/plugins/`):** Manifest-declared capabilities and owner-only workflows.

## Commands & Verification

- Zero external npm dependencies (Node.js 22+ built-ins only; ADR 001).
- JS test suite (dashboard, Personal WA sidecar, Firecrawl UI, router overlay): `npm test`
- Python unit tests: run `native/tests/` with `PYTHONPATH=native/plugins:native/scripts` (tests importing `upstream.py` require `HERMES_SOURCE` on VPS/CI).
- Deploy: pushes to `main` run `.github/workflows/deploy-native.yml` -> SSH forced-command receiver (`native/scripts/receive_deploy.py`) -> isolated test gate -> atomic release activation & rollback (`native/scripts/deploy_host.py`).

See [`AGENTS.md`](AGENTS.md), [`FEATURES.md`](FEATURES.md), and [`native/README.md`](native/README.md) for contracts and locked decisions.
