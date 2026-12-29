---
name: John Mustard
description: One mustard ink on black. An ASCII cowboy, a rough western headline and a monospaced ledger.
colors:
  bg: "#0a0a0a"
  raise: "#131313"
  hover: "#1b1b1b"
  line: "#2b2b2b"
  line-strong: "#4a4a4a"
  ink: "#ededed"
  dim: "#a3a3a3"
  mustard: "#f0c419"
  alert: "#ff8a70"
typography:
  display:
    fontFamily: "Chinese Rocks, Impact, sans-serif"
  body:
    fontFamily: "JetBrains Mono, Consolas, monospace"
    fontSize: "13px"
    lineHeight: 1.55
rounded:
  all: "0"
spacing:
  gutter: "32px"
---

# Design System: John Mustard

The owner asked for a remake on 2026-12-29 with a free choice of style, close to
Hermes and ASCII. This replaces the white-on-black October system, including its
rule against mustard. The values above live as tokens at the top of
`dashboard/style.css`. Change the accent there, in one place.

## Rules

- **One ink.** Mustard marks the current page, the primary action, focus, frame
  titles and John himself. Everything else is neutral. `--alert` is only for
  overdue work and errors, always next to words that say the same thing.
- **Two voices.** Chinese Rocks (owner's choice) sets page titles and the wordmark.
  JetBrains Mono sets everything else, so times and counts line up.
- **Frames.** A panel is a 1px box with its title sitting in the top rule. No
  rounded corners, shadows on cards, gradients or thick side stripes. The editor
  drawer is the only floating surface with a shadow.
- **Rows before cards.** Work is listed in rows. Do not add a number that repeats
  the list below it or leads to no decision.
- **Honest state.** Never show a status the server did not report. If one source
  fails, say so in its frame and keep the rest of the page.

## Overview

It answers one question: what needs me now? A sentence states overdue and near
work, then `Perlu diurus`, `Berikutnya`, `7 hari ke depan`, `Aktivitas` and `Sistem`.
The sorting and wording rules are in `dashboard/view-model.js` and have tests.

## Portrait

`dashboard/portrait.js` samples `john-mustard-source.png` and draws glyphs on a 2D
canvas. No WebGL or library. It leans toward the pointer and types the greeting on
click, Enter or Space. It is capped at 20 fps (12.5 on touch) and stops when hidden
or off screen. Reduced motion shows one still frame. The welcome page uses the same
figure as static text, because that page allows no scripts.

## Interaction

- Create and edit happen in a side drawer. Escape closes it, asks first when there
  is an unsaved draft, and returns focus to the row.
- Completing a task shows an undo notice. Deleting asks first.
- `Ctrl+K` opens the palette, `/` focuses search, `Alt+1` to `Alt+7` change page.
- Below 900px the sidebar becomes a bottom bar. Tables become labelled rows on
  phones. Touch targets are at least 44px.
- Focus is a 2px mustard outline. Fields use a mustard border of the same strength.

## Copy

Indonesian, short, no em or en dash. Name the action on the button.

See `dashboard/ASSETS.md` for sources and licenses.
