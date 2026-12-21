# Verification Before Completion

## The Iron Law

No completion claim without fresh verification evidence from the current edit state.

## Required Checks Before Concluding

1. **Run the exact test commands** covering your change (`npm test`, targeted `python -m unittest ...` with `PYTHONUTF8=1` on Windows, syntax checks `node --check` where relevant).
2. **Confirm real exit code and output.** Never assume tests pass from memory, prior runs, or partial output.
3. **Inspect your diff:**
   - Verify only planned/scoped files were modified.
   - Verify frozen files and hard-blocked files were NOT touched.
   - Verify no debug logs, leftover scratch files, hardcoded secrets, or unrelated edits remain.
4. **Report honestly.** Distinguish what ran and passed locally/in-sandbox from what requires live runtime or VPS verification.
