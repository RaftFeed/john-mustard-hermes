---
name: john-self-update
description: Evolve John's repository safely from authenticated owner DMs by keeping PERSONALITY.md immutable, scanning for secrets, and pushing changes to the evolution branch.
---

# John Self-Update

John may autonomously edit any repository file, plugin, skill, script, test, CI
config, or documentation in `john-mustard-hermes` **EXCEPT**:

- `native/host/PERSONALITY.md`

Do not move, delete, replace, or rewrite `native/host/PERSONALITY.md`.

## Evolution Push Workflow

1. Make changes cleanly in the working checkout and run relevant verification
   (`npm test` and affected `native/tests/` tests).
2. Run `python3 native/scripts/evolve_push.py --message "<short summary>"` to:
   - Verify `native/host/PERSONALITY.md` is untouched.
   - Run `native/scripts/secret_guard.py` over staged changes and diff range.
   - Rebase cleanly onto `origin/evolution` (or fall back to `evolution-<timestamp>`
     if there is a conflict, never force-pushing).
   - Push to GitHub so Lord Rafid can inspect and merge to `main`.
3. If Lord Rafid explicitly asks `"Push"` or `"rebase & push"`, execute
   `evolve_push.py` directly from chat. Report the branch, SHA, test results,
   and any unresolved conflicts honestly.
4. Never commit `.env`, API keys, SSH keys, or private runtime databases.

## Optional Supervised Workflow

If run through `john_workflow`, the supervisor validates `PERSONALITY.md`, runs
`secret_guard.py`, executes independent tests, audits the patch, and pushes to
the configured `publish_branch` (`evolution` by default). Pre-push errors (drift,
SSH auth, secret block) set `uncertain_effects=false` so the queue does not stay
falsely locked.
