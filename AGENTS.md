# Agent Guidelines

Read `docs/AI_RULES.md` and `FEATURES.md` before making any changes.
Read `PROJECT_CONTEXT.md` for current project context; refresh it at meaningful checkpoints and before each task commit, following the global `project-context` skill when available.

- Zero npm dependencies (Node.js 22 built-ins only, ADR 001).
- Fast commands `#` go to `src/commands.js` (no LLM).
- Always verify with `npm test` before concluding tasks. Never weaken or delete existing tests.
