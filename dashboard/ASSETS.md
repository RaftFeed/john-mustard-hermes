# Dashboard asset sources

Three.js r180 (MIT), vendored client-side only; no npm package or build step.
https://github.com/mrdoob/three.js/tree/r180/build
License: vendor/three-LICENSE.txt. Rendering uses a shallow textured plane with
pointer perspective, not a reconstructed 3D character mesh. The prior generic
head scan and unused GLTF loader have been removed.

john-frontier.png: generated with the built-in imagegen tool on 2026-10-21.
Original: C:/Users/rafid/.codex/generated_images/01a15a98-c126-77c0-9d8c-e5ba2321348f/exec-91952eb3-1317-4cb2-869d-f97f9aa1e7ce.png
The exact generation prompt is embedded in PNG metadata. Transparent monochrome
scratchboard portrait inspired by John Marston; not official Rockstar artwork.

John Narrow: static Latin subset derived from Google Fonts Roboto Flex,
wdth=85, wght=300, opsz=72; other axes at source defaults. Name records changed
to John Narrow. FontTools 4.65.0 performed instancing and subsetting; no dependency
added to the application. The generated TTF is 47,088 bytes.
https://github.com/google/fonts/tree/main/ofl/robotoflex
Rye: Latin subset of Google Fonts Rye for the western wordmark.
https://github.com/google/fonts/tree/main/ofl/rye
DM Sans: Google Fonts, retained for readable controls and tables.
https://github.com/google/fonts/tree/main/ofl/dmsans
All font sources use SIL Open Font License; license files are stored beside them.

Hermes actual heading font: Rules Gothic Condensed, verified from the official
site CSS on 2026-10-21. It is a Blaze Type commercial family; no font file from
Hermes was copied. John Narrow is an explicit alternative, not an exact match.
https://hermes-agent.nousresearch.com/
https://blazetype.eu/typefaces/rules-gothic/
John retains its own mark and name. All shipping assets are served locally.

ASCII rendering uses the official Three.js r180 AsciiEffect addon (MIT), vendored
as vendor/AsciiEffect.js. Source:
https://github.com/mrdoob/three.js/blob/r180/examples/jsm/effects/AsciiEffect.js
One modification sets generated cell dimensions through DOM style properties
instead of inline HTML style attributes, preserving the dashboard CSP. Rendering
uses an opaque black buffer and inverted ASCII for white characters on black.
