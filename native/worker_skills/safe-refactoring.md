# Safe Refactoring

Use when modifying, splitting, renaming, or cleaning up heavy or existing modules without changing observable behavior.

## Rules

1. **Characterize first.** Before refactoring existing logic, ensure tests lock down current observable behavior (inputs, outputs, error paths, edge cases). Add characterization tests if missing.
2. **Micro-steps only.** Make one cohesive structural move at a time (extract helper, rename symbol, tighten boundary). Never mix unrelated behavior changes into a refactor diff.
3. **Keep public contracts intact.** Preserve function signatures, return shapes, CLI flags, SQLite columns, and error types unless the accepted plan explicitly changes them.
4. **Atomic diffs.** Keep changes small and strictly scoped to planned files (`Berkas`). Revert speculative cleanups outside scope.
5. **Check callers and history.** Read all callers and run `git log -n 5 -p -- <file>` before altering established behavior or output formats.
6. **Re-verify after every move.** Run targeted tests after each structural step and inspect `git diff` to confirm zero unintended behavior drift.
