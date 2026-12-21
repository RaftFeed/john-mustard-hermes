# Project Context Discipline

Keep `PROJECT_CONTEXT.md` accurate whenever a change alters locked behavior, runtime boundaries, or active architecture.

## Rules

1. **Read before changing.** Check `PROJECT_CONTEXT.md` before editing so you never revert locked decisions or prior fixes.
2. **Update inside the candidate patch.** When your change introduces or modifies a runtime contract, workflow rule, or verified milestone, reconcile `PROJECT_CONTEXT.md` in the same patch (if listed in plan scope or working on a repo directly).
3. **Keep it concise and bounded:**
   - Stay compact (~250 lines max); prune superseded details instead of appending endless prose.
   - Keep at most 5 recent checkpoints.
   - Never fabricate a commit SHA before a commit exists.
   - Separate verified automated test results from unverified live runtime/WhatsApp behavior.
