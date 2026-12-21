# Search First (Reuse Before Writing)

Before writing any new helper, parser, test fixture, or integration:

1. **Search the repository first.** Grep `native/plugins/`, `native/scripts/`, `skills/`, and `tests/` for existing utilities, constants, patterns, and fixtures.
2. **Prefer single source of truth.** Import and extend existing authoritative modules (for example `workflow_scope.py`, `frozen.py`, `shared_delivery.py`) rather than duplicating allowlists, parsers, or formatters.
3. **Respect zero-dependency contracts.** In `john-mustard-hermes`, never add npm packages to `package.json` (ADR 001: Node.js 22+ built-ins only) and prefer Python stdlib over extra packages.
4. **Reuse existing test harnesses.** Match the repo's `unittest` / `node:test` patterns and isolated temp-dir fixtures so tests stay fast and hermetic.
