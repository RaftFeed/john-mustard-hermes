# Frontend Design

Use conditionally when editing `dashboard/` or building web UIs in Route B repositories. Skip for backend-only or non-UI tasks.

## Principles

1. **Intentional visual hierarchy.** Pick a clear aesthetic direction appropriate to the product. Establish strong contrast between display headings, body copy, labels, and muted metadata.
2. **Layout discipline.** Favor clean alignment, generous spacing, predictable grids, and mobile-safe reflow without horizontal overflow. Keep tap targets comfortable (`>= 44px` on mobile).
3. **Color & typography restraint.** Use a cohesive palette with one purposeful accent and readable body sizing. Avoid generic default gradients, cluttered card soup, or low-contrast muted text.
4. **Anti-slop UI.** Avoid decorative filler badges, redundant wrappers, fake stats, or placeholder marketing copy. Every control and label must earn its space.
5. **Real states.** Handle loading, empty, error, and disabled states explicitly. Keep keyboard focus styles visible and semantic HTML intact.
6. **Zero unnecessary deps.** Respect repository constraints (e.g., ADR 001 zero npm dependencies in `john-mustard-hermes`).
