# Systematic Debugging (Root Cause First)

Never apply a symptom patch or guess-and-try edit. Diagnose first, fix once.

## Workflow

1. **Reproduce with concrete evidence.** Capture the exact failing command, stack trace, input, and observed vs expected output.
2. **Trace the real execution path.** Read the code that actually runs at runtime (not legacy `src/` when `native/` is active). Check recent changes with `git log -n 5 -p -- <file>`.
3. **Isolate the root cause.** Verify one hypothesis at a time by reading code, logs, or running targeted tests. Identify *why* the invariant broke, not just where the error surfaced.
4. **Write a failing test first.** Add a focused regression test (or planned test update) that fails on the baseline and proves the bug exists.
5. **Apply the minimal root-cause fix.** Fix the underlying cause cleanly without masking errors or bypassing guards.
6. **Verify full impact.** Re-run the new test plus related existing suites to confirm zero regressions.
