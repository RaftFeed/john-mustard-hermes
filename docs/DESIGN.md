---
name: John Mustard — Hermes edition
description: A monochrome frontier portrait and precise operational controls for John.
colors:
  paper: "#000"
  surface: "#121212"
  ink: "#fff"
  muted: "#a6a6a6"
  line: "#303030"
  field: "#080808"
  field-border: "#505050"
  primary-hover: "#d9d9d9"
  secondary: "#141414"
  secondary-border: "#454545"
  secondary-hover: "#242424"
typography:
  display:
    fontFamily: "John Narrow, sans-serif"
    fontSize: "clamp(76px,8.2vw,104px)"
    fontWeight: 300
    lineHeight: 0.94
    letterSpacing: "-0.025em"
  headline:
    fontFamily: "John Narrow, sans-serif"
    fontSize: "52px"
    fontWeight: 300
    lineHeight: 1.05
    letterSpacing: "-0.02em"
  brand:
    fontFamily: "Rye, serif"
    fontSize: "19px"
    fontWeight: 400
    lineHeight: 1.15
    letterSpacing: "-0.02em"
  title:
    fontFamily: "DM Sans, sans-serif"
    fontSize: "19px"
    fontWeight: 500
    letterSpacing: "-0.02em"
  body:
    fontFamily: "DM Sans, sans-serif"
    fontSize: "14px"
    lineHeight: 1.5
  label:
    fontFamily: "DM Sans, sans-serif"
    fontSize: "13px"
    fontWeight: 450
  code:
    fontFamily: "Consolas, Cascadia Code, monospace"
    fontSize: "13px"
    lineHeight: 1.8
rounded:
  control: "5px"
  pill: "4px"
  callout: "6px"
  container: "12px"
spacing:
  compact: "8px"
  control: "12px"
  row: "16px"
  section: "24px"
  desktop-gutter: "38px"
components:
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    rounded: "{rounded.control}"
    padding: "9px 16px"
  button-primary-hover:
    backgroundColor: "{colors.primary-hover}"
  button-secondary:
    backgroundColor: "{colors.secondary}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "9px 16px"
  button-secondary-hover:
    backgroundColor: "{colors.secondary-hover}"
  input:
    backgroundColor: "{colors.field}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "10px 11px"
  editor:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.container}"
    padding: "23px"
---

# Design System: John Mustard

## Overview

**Creative North Star: "Monochrome frontier catalog"**

John's Hermes edition uses a pure black canvas, white typography, quiet neutral rules, and one interactive ASCII cowboy portrait. Light narrow headings and a western wordmark give the assistant an identity; readable controls and dense rows support the owner's everyday work. This replaces the former warm white and mustard visual identity.

The portrait supplies the expressive character as white ASCII marks with shallow input-driven perspective. Operational surfaces remain restrained, with explicit Indonesian labels, visible actions, and text that explains actual state. The Hermes website informs the visual direction; John keeps its own name and mark.

**Key Characteristics:**
- Black and white with neutral gray hierarchy.
- Locally hosted John Narrow headings, Rye wordmark, and DM Sans controls.
- One interactive ASCII cowboy portrait alongside flat operational rows.
- Explicit state text and distinct border treatments.

## Colors

White is the primary action color; the rest of the palette builds neutral separation on black. Frontmatter values are normative and retain the CSS source notation.

### Primary

- **Ink white:** Main text, selected navigation, primary actions, focus outlines, and selection. Inverse controls use black text.
- **Primary hover gray:** Softens the white action surface on hover without adding a chromatic accent.

### Neutral

- **Paper black:** Application canvas, navigation, and login background.
- **Surface charcoal:** Editors, loading regions, and neutral status pills.
- **Muted gray:** Supporting interface text.
- **Rule gray:** Structural dividers and table boundaries.
- **Field near-black / field border:** Separate editable controls from nearby surfaces.
- **Secondary charcoal / border / hover:** Outlined secondary actions and their hover state.

**The Monochrome Rule.** Keep interface accents and status treatments neutral. Use state words and border shape to distinguish outcomes.

## Typography

**Display Font:** John Narrow, sans-serif fallback; locally served static Roboto Flex Latin instance (wdth 85, wght 300, opsz 72). This is an explicit substitute for the commercial Rules Gothic Condensed identified in the official Hermes CSS, not an exact font match.

**Brand Font:** Rye, serif fallback; limited to the brand wordmark.

**Body Font:** DM Sans, sans-serif fallback; locally served variable face.

**Code Font:** Consolas, Cascadia Code, monospace fallback.

The light narrow display voice belongs to overview and page headings. Rye supplies the western brand wordmark. DM Sans carries navigation, forms, tables, and explanatory text. Times and counts use tabular numerals.

The overview display and page headline roles follow the frontmatter. At widths up to (720px), the overview title becomes (76px) and page headings become (38px); up to (440px), the overview title becomes (64px). Section titles use the title role; row titles use (14px), table content (13px), and metadata generally (12px). Paragraphs use a more open line-height (1.65). Login headings use the display face at (84px), reducing to (64px) on mobile. The sidebar wordmark uses (19px), reducing to (17px) on mobile; the login wordmark uses (24px).

## Layout

Desktop uses a persistent sidebar (208px), a topbar (66px), and a centered main region capped at (1530px), with desktop gutters from the spacing tokens. Overview copy and portrait form two columns; agenda and activity continue in two quieter columns below a workload strip.

At widths up to (1150px), the sidebar narrows to (182px), content gutters become (25px), and prompt history stacks. Editors stack beneath their table through (1549px). From (1550px), an open editor shares a grid with a table column of at least (680px) and an editor column of (360px), separated by (24px). Tables retain a minimum width of (680px) and scroll within their own wrapper.

At widths up to (720px), navigation becomes a horizontally scrollable row, the topbar becomes (58px), content uses at least (18px) side gutters, agenda and activity columns stack, and paired fields become one column. The title and cowboy retain a two-column identity panel with a (12px) gap and column ratio (1:0.9). Portrait height is (300px), reducing to (260px) up to (440px), compared with (330px) on desktop. The camera adjusts to fit the illustration horizontally. Navigation remains reachable and actions remain visible. At the user's (699px) viewport, the side-by-side identity panel was visually verified with no document overflow. The ASCII refinement was visually verified at (1265px), with document width matching the viewport and Enter changing the output. The earlier (699px) check predates ASCII; the ASCII version at (699px) and (390px) has not been visually verified.

## Elevation & Depth

Most surfaces are flat: tonal fills and thin rules establish hierarchy. Editors, tables, dialogs, and connection panels do not carry decorative shadows. A toast alone uses a floating shadow (`0 8px 35px #0006`); the dialog backdrop uses `#000b`.

The portrait uses a transparent scratchboard PNG on a shallow Three.js textured plane, converted into white ASCII marks by the official r180 AsciiEffect. Its character ramp is ` .,:;ox%#@`, resolution (.25), with inversion enabled and an opaque black renderer clear. It is a print in 3D space, not a reconstructed character mesh. It renders on input, resize, load, and visibility changes rather than continuously. Pointer movement tilts the plane; click or native Enter/Space activation changes its angle. Reduced motion keeps the portrait static. CSS transitions are also disabled under reduced motion.

## Shapes

Controls have gently rounded corners, while containers use the larger container radius in the frontmatter. Pills use the smallest radius; callouts, code blocks, and toasts use the intermediate radius. Thin neutral borders organize content. Icons are monochrome inline SVG strokes (18px, stroke width 1.5), rather than colored illustrations.

## Components

### Buttons

Primary actions are white with black text. Secondary actions use a charcoal fill and neutral border; quiet actions use transparent backgrounds and subdued text. Standard buttons have a minimum height (40px). Disabled buttons reduce opacity to (.5). Focus-visible outlines are white (2px), offset by (4px). Background and color transitions last (.15s). Destructive actions retain explicit confirmation wording and the same monochrome language.

### Inputs / Fields

Fields use near-black fills, neutral strokes, and white text and carets. Focus lightens the border to `#aaa` and retains the shared keyboard outline. Labels stay visible above fields. Textareas resize vertically; code editors use the code type role. Paired fields stack on mobile.

### Navigation

Neutral labels and drawn icons sit on black. The current page inverts to white with black text and a heavier weight (600). Hover uses `#151515` with white text. Desktop rows have a minimum height (38px); mobile navigation rows use (44px).

### Status pills

Compact labels use a small radius and explicit state text. The filled variant inverts to white and black; warnings use a dashed border; errors use a double border with an outer white outline. The implementation retains legacy color class names, but their visible treatment is monochrome.

### Tables / Containers

Tables use a near-black container, charcoal header, neutral rules, and a subdued hover fill. Editors use the surface charcoal fill and a border (`#383838`). Connection panels use `#0b0b0b`. Empty states use dashed borders. Prefer rows for operational information and preserve readable titles, scope labels, and visible row actions.

### Interactive ASCII portrait

The locally served transparent scratchboard cowboy illustration was generated with imagegen on 2026-10-21, inspired by John Marston; it is not official Rockstar artwork. Three.js r180 and its locally vendored AsciiEffect render the illustration as interactive white ASCII on black; there is no GLB character or GLTF loader. The same PNG is an actual HTML image fallback when WebGL is unavailable. The generated ASCII output is hidden from assistive technology. Its enclosing native button has the accessible action label “Putar potret ASCII John Mustard”, a visible keyboard focus outline, and a short interaction hint. The hint hides under reduced motion. Three.js, AsciiEffect, all three font faces, and the PNG are served locally without an npm dependency. See `dashboard/ASSETS.md` for sources, licenses, and the original generation path; the PNG metadata retains the generation prompt.

## Do's and Don'ts

### Do:

- **Do** use white inverse surfaces for primary actions and current navigation.
- **Do** preserve explicit state labels, visible focus, and border distinctions.
- **Do** use condensed type for display and DM Sans for operational content.
- **Do** preserve local asset provenance and the portrait's generated-art disclosure.
- **Do** keep table overflow inside its container and stack editors at the implemented breakpoint.

### Don't:

- **Don't** restore mustard accents or warm white content surfaces.
- **Don't** replace state words with color-only indicators.
- **Don't** add movement outside the portrait or ignore reduced motion. Owner-approved idle motion must remain subtle, pausable, and suspend when offscreen or hidden.
- **Don't** describe integrations as healthy without actual configured or probed state.


### Calm portrait motion (21 October 2026)

The owner selected calm motion: the ASCII cowboy breathes and gently turns, eases toward pointer input, and nods once when greeted by click/keyboard. A dedicated pause toggle remains available. ASCII redraws are capped at 20 fps (12.5 fps on coarse pointers); hidden/offscreen and reduced-motion states suspend the loop. Navigation uses a brief opacity transition, buttons acknowledge presses, and notices reveal on action. No additional motion library or npm dependency.
