---
version: 1
slug: "dashboard-index-html"
primary_target: "dashboard/index.html"
related_targets: ["dashboard/app.js","dashboard/style.css"]
---

# Dashboard redesign

Mode: Operate. User requested Hermes-inspired black and white and Three.js assets.
Preserve all management functions, authorization, API contracts, and Indonesian copy.
Code-led implementation. Official Hermes Agent website is the visual reference.

Grounded directions: Hermes terminal, research archive, optical instrument panel,
sculpture conservation desk, digital sculpture catalog, type specimen, agent notebook.
The assigned fifth direction is a digital sculpture catalog (seed 8e2122a1).
Timetable challenger declined: rotated slides impair tables; retain explicit state cells.
Metro challenger declined: oversized tiles obscure editing; retain one strong type scale.
The pinned monochrome palette outranks challenger color systems.

## Direction contract

THESIS: One engraved cowboy portrait gives John an identity; everyday operations use quiet
rows and legible controls rather than repeating decorative cards.
OWN-WORLD: Pure black, white, neutral grays; locally hosted John Narrow display, Rye wordmark,
and DM Sans controls. Inverse white primary actions. Drawn monochrome SVG icons.
STORY: Owner sees actual pending work and next agenda, then opens an editor or history.
FIRST VIEWPORT: Narrow persistent navigation, compact topbar, large John wordmark on
left and an cowboy illustration on a shallow Three.js plane on right; compact workload strip then agenda
and activity rows. The primary navigation action opens to-do. Narrow layouts keep the
title and portrait side by side and keep all navigation reachable.
FORM: Digital sculpture catalog, fifth grounded direction, seed 8e2122a1. Pointer
movement gently changes the printed plane angle; owner-approved calm idle motion is pausable; no fake health signal.
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

Tokens: black #000000, surface #121212, rule #303030, secondary #a6a6a6,
white #ffffff. All statuses remain distinguishable by text and border shape.

## Requested refinement — Hermes typography and John Marston

The user rejected the Barlow approximation and requested John Marston/RDR2 cowboy
references. Official Hermes CSS identifies Rules Gothic Condensed. No license was
provided for that commercial font, so John Narrow is explicitly a substitute.
John Narrow is a static Roboto Flex Latin instance (wdth85, wght300, opsz72).
Rye is limited to the brand wordmark. DM Sans remains for controls and data.

The generic GLB head was replaced with a generated transparent black-and-white
scratchboard cowboy portrait. It is displayed on a shallow Three.js plane with
input-driven perspective, not presented as a reconstructed 3D character. The same
image is an HTML fallback when WebGL is unavailable. Reduced motion disables tilt.
Black-white palette, management functions, state labels, and API contracts remain.
At the user's actual 699 px viewport the title and cowboy sit side by side; there
is no document overflow. Narrower layouts use the same two-column identity panel
with a camera that fits the image horizontally. No claim of exact font matching.

## Interactive ASCII portrait

The cowboy illustration now supplies the texture for Three.js AsciiEffect r180.
Pointer movement tilts the plane; clicking or pressing Enter/Space changes its
angle. Reduced motion keeps the portrait still. Rendering occurs on input, resize,
load, and visibility changes, with no idle loop. WebGL failure retains the source
illustration. ASCII stays outside assistive reading; its enclosing native button
has an action label. No npm package added.


## Calm motion refinement

Owner selected a living but quiet ASCII portrait: subtle idle sway, pointer easing, one greeting nod, pause/resume, and suspension when hidden/offscreen or reduced motion is enabled. Controls use short press feedback; navigation/content and notifications retain fast, restrained transitions. Existing colors, typography, management behavior, and authentication remain.
