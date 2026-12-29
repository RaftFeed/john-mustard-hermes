# Dashboard ASCII Remake Implementation Plan

**Goal:** Rebuild John's dashboard as a terminal-like control room: one mustard ink on black, a live ASCII portrait, and an overview that answers "apa yang perlu kuurus sekarang?".

**Architecture:** Keep the server, API, auth and `memory-explorer.js` contracts. Replace the accreted stylesheet, the shell and the overview, and replace Three.js with a small 2D canvas ASCII renderer. No backend route is added: the overview reads the existing `overview`, `todos` and `agenda` resources.

**Tech Stack:** Vanilla ES modules, CSS, Canvas 2D, Node.js 22 built-ins.

**Spec:** Owner request of 2026-12-29 (free style choice, ASCII, close to Hermes, great UX, polished).

## References and what each one gives

| Reference | Taken | Left out |
|---|---|---|
| Hermes TUI (`nousresearch.com`) | One ink on one ground, portrait left/right of facts, rules instead of cards | Blue, serif pixel type |
| Hermes site (`hermesagent.com`) | Large condensed heading against small text | Marketing layout, engraving |
| SRCL (`sacred.computer`) | Titles set into the frame line, key hints beside actions, inverted selection | All-caps body, pure monospace grid |
| John's own history | Black canvas, Chinese Rocks, Marston portrait, greeting line | The reverted RDR2 journal and warm paper |

## Global Constraints

- Zero npm dependencies. CSP stays `script-src 'self'; style-src 'self'`: no inline style attributes in markup.
- UI language is Indonesian. No em or en dash in UI copy.
- Text contrast is at least 4.5:1. Targets are at least 24px, 44px on touch. Reduced motion shows a static portrait.
- State is always written in words. Colour only supports it.
- Existing test assertions stay unchanged.

## Design tokens

`--bg #0a0a0a`, `--raise #131313`, `--line #2b2b2b`, `--ink #ededed`, `--dim #a3a3a3`, `--mustard #f0c419`, `--alert #ff8a70`. Radius 0. Display: Chinese Rocks. Everything else: JetBrains Mono (OFL, subset, local).

## Review Focus

- A cached service worker keeps serving the old `app.js` and `style.css` after a deploy: static files must be network-first.
- An undated or 200-character task must not break the "Perlu diurus" row.
- Completing a task by mistake must be reversible from the toast.
- `todos` or `agenda` failing must not blank the overview.
- A read-only prompt must not offer save or activate buttons that always return 403.

### Task 1: Pure view logic (`dashboard/view-model.js`)

**Produces:** `attention(todos, now)`, `weekAhead(todos, agenda, now)`, `relative(ts, now)`, `sortTodos(rows, now)`, `todoViews(now)`, `agendaViews(now)`; all dates in WIB.

- [x] Failing tests in `tests/dashboard-view-model.test.js`: overdue first, 48-hour window, undated excluded, WIB day boundary, relative wording.
- [x] Implement, then `node --test tests/dashboard-view-model.test.js` passes.

### Task 2: ASCII portrait (`dashboard/portrait.js`)

**Produces:** `mountPortrait(button)`, `unmountPortrait()` (same names as today).

- [x] Sample the photo to a glyph grid, draw from a glyph atlas, 20 fps cap, stop when hidden, offscreen or reduced motion.
- [x] Remove `dashboard/vendor/`, `john-frontier.png` and unused fonts with their routes.

### Task 3: Shell, stylesheet and overview

- [x] Rewrite `index.html`, `style.css`; bottom tab bar on phones; tables become stacked rows on phones; editor becomes a side drawer.
- [x] Overview: hero, "Perlu diurus", "Berikutnya", "7 hari ke depan", "Aktivitas", "Sistem".
- [x] To-do and agenda get view filters with counts; undo toast.
- [x] Graph canvas colours follow the tokens.

### Task 4: Service worker, welcome page, docs

- [x] `sw.js` network-first with a new cache name, covered by a test.
- [x] Welcome page shows a static text portrait.
- [x] Update `docs/DESIGN.md`, `dashboard/ASSETS.md`, `native/DASHBOARD.md`, `FEATURES.md`, `PROJECT_CONTEXT.md`.

### Verification

- [x] `npm test`; affected Python: `test_deploy_dashboard`, `test_dashboard_memory` (`test_dashboard_native` needs the full Hermes install, so the VPS gate runs it).
- [x] Browser at 1440, 768 and 375 px: every page, editor, palette, split, undo, keyboard, reduced motion.
