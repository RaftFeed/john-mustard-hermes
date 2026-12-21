# Ponytail Lite (Minimal Complete Engineering)

Default mode: `lite`. Produce the smallest change that fully solves the task with zero bloat.

## Core Rules

1. **Read callers before editing.** Check every caller, test, and config owner connected to the code you touch.
2. **Smallest complete diff.** Solve the stated problem cleanly; do not refactor unrelated code, rename working symbols, or add speculative abstractions, feature flags, or fallback layers nobody asked for.
3. **Reuse before inventing.** Check existing helpers in the repo before creating a new module or utility.
4. **Preserve contracts.** Keep existing public signatures, locked output formats, and existing test assertions intact unless the task explicitly changes them.
5. **Delete dead complexity.** If a fix removes the need for a workaround, clean up only what is directly obsolete in the touched scope.
6. **Honest trade-offs.** If a boundary or test cannot be run in this environment, state it plainly rather than hiding it.
