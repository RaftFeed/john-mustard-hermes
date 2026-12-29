# Dashboard asset sources

Everything is served locally. No npm package, build step or CDN.

- `john-mustard-source.png`: photo supplied by the owner. Used for the ASCII
  portrait, the welcome page and the app icon.
- `ChineseRocks.ttf`: heading font requested by the owner. See
  `assets/ChineseRocks-SOURCE.txt`.
- `JetBrainsMono-{Regular,Medium,Bold}.ttf`: Latin and box-drawing subset of
  JetBrains Mono (no ligatures), made with FontTools `pyftsubset`, about 50 KB each.
  SIL Open Font License, see `assets/JetBrainsMono-OFL.txt`.
  https://github.com/JetBrains/JetBrainsMono

The welcome page loads its fonts as `/welcome/JohnNarrow.ttf` and
`/welcome/DMSans.ttf`. These are old names for Chinese Rocks and JetBrains Mono:
the public tunnel opens only those paths.

Removed on 2026-12-29: Three.js, AsciiEffect, Rye, DM Sans, John Narrow and the
generated `john-frontier.png`. They remain in Git history.
