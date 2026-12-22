# Build & Error Resolver

Use during revision rounds, test failures, or broken builds to fix root causes with minimal churn.

## Workflow

1. **Reproduce first.** Run the exact failing command or test and read the full traceback / error output. Do not guess.
2. **Trace to root cause.** Inspect the failing line, its callers, and recent changes (`git diff`, `git log -n 5 -p -- <file>`). Separate symptom from cause.
3. **Minimal surgical diff.** Change only what is needed to fix the root cause and satisfy the failing contract or Judge finding. Never suppress errors, skip tests, or weaken existing assertions.
4. **Check adjacent invariants.** If the fix touches a shared helper, schema, or boundary, verify sibling callers still hold.
5. **Re-verify completely.** Re-run the failing test and the relevant suite after the edit. Confirm exit code `0` and clean `git status`.
