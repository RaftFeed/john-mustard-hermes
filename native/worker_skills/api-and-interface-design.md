# API and Interface Design

Use when adding or modifying tools, module boundaries, CLI flags, SQLite schemas, or adapter contracts.

## Rules

1. **Smallest clear contract.** Expose only the parameters and fields actually needed. Prefer explicit, typed defaults (e.g., opt-in booleans defaulting to `false`) over hidden magic.
2. **Backward compatibility by default.** Adding an optional parameter or DB column must not break existing callers or pre-existing databases. Use defensive `ALTER TABLE` / `IF NOT EXISTS` migrations with safe defaults.
3. **Validate at the boundary.** Check types, allowed enums, paths, and bounds before executing work or mutating state. Fail closed on malformed input.
4. **Keep internal secrets and plumbing hidden.** Never leak tokens, host paths, credentials, or internal capabilities in returned JSON, tool output, or error strings.
5. **Deterministic outputs.** Return stable, structured shapes (JSON dicts or explicit dataclasses/named fields) so callers and tests do not rely on prose parsing.
6. **Single source of truth.** Reuse existing allowlists, helpers, and constants rather than duplicating validation rules across modules.
