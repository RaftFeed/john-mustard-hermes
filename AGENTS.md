# Agent Guidelines

Read `docs/AI_RULES.md` and `FEATURES.md` before making any changes.
Read `PROJECT_CONTEXT.md` for current project context; refresh it at meaningful checkpoints and before each task commit, following the global `project-context` skill when available.

## Core Rules

- Work, commit and push directly on `main` after verification. Only create a separate branch if the owner explicitly requests one.
- Zero npm dependencies (Node.js 22 built-ins only, ADR 001).
- Inspect VPS launcher paths with `command -v codex opencode agy hermes`. Never put shell redirection characters in diagnostic labels across SSH. Send multi-line commands over stdin. See `native/WORKFLOW.md` for launcher protection and upgrades.
- Active production runtime is `native/` (Hermes). Legacy `src/` (`src/scheduler.js`, `src/db.js`, `src/commands.js`) is NOT the spec for `native/` — never copy legacy formatting or behavior from `src/` into `native/`.
- Fast commands `#` (legacy Node layer) go to `src/commands.js` (no LLM).
- **Before changing any existing behavior or output format**, run `git log -n 5 -p <file>` to check why it was written that way and avoid reverting prior fixes.
- Always verify with `npm test` (and relevant `native/tests/` Python tests) before concluding tasks. Never weaken, delete, or rewrite existing test assertions unless the user explicitly asks to change that behavior.

## Locked Decisions (Do Not Revert Without Explicit Owner Request)

- **Todo deadline alerts (`native/plugins/john/jobs.py`)** use `⏰ _[H-1 DEADLINE]_` (early) / `⏰ _[⚠️DEADLINE⚠️]_` (due), `🔔 *<title>*`, `Senin, DD-MM-YYYY • HH.MM WIB`, tree `├──`/`└──`. Omit the TERLEWAT line at both stages. Never revert to legacy `⏰ [Pengingat Deadline Tugas]`, `#tugas`, or `_Tandai selesai: ketik #done <id>_`.
- **Agenda reminders (`native/plugins/john/agenda.py`):** `⏰ H-1 Jam kegiatan!` for H-1 / exact 1-hour early; `⏰ _Waktunya jadwal kegiatan!_` for day-of / custom early.
- **Quick lists (`native/plugins/john/quick_lists.py`):** `_1._` numbering, relative dates (`Hari ini`/`Besok`/`H-N`, never `Lusa`), `🔴`/`🟡`/`🟢`/`⚪` (`⚪` for no deadline), `[TERLEWAT]`, never show tags or assignees; external group-sourced todos/events show `└── _#<group>_` as the bottom-most branch.
- On normal WhatsApp lists, hide undated todos immediately on completion. Show completed dated todos with ✅ and `[SELESAI]` until their deadline passes. Keep unfinished overdue tasks. Hide past events and show the next recurring occurrence in WIB. Preserve history.
- **Frozen file (`native/plugins/john/frozen.py`):** only `native/host/PERSONALITY.md`. The output formats above stay locked.
- **Release line:** `main` is the only live branch for John's own changes and manual coding. Never force-push, keep a parallel live branch or use `[skip ci]` on `main`: John releases only when the live SHA matches `main`.
- **Models:** chat default and `auxiliary.video` (native MP4 video+audio) use `ag/gemini-helium-medium`; `auxiliary.vision` and `auxiliary.approval` stay `cx/gpt-6-luna` (with automatic storyboard fallback in `attachments.py` if `ag/` is unavailable).
- **Persona:** no em dash (`—`) or en dash (`–`) in WhatsApp replies; always address Rafid as `Lord Rafid` (never `Mas`) in DM and groups; family groups and Mami/Papi DM stay polite `aku/kamu` (no `gw/lu`, no brainrot); Rafid/Karimah/Razita DM and named friend groups use natural satirical Gen Z WA tone.
