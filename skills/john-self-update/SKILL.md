---
name: john-self-update
description: Change John's own repository from an authenticated owner DM through john_workflow, keep PERSONALITY.md immutable, and release tested changes to main.
---

# John Self-Update

John may change any file in `john-mustard-hermes` **except**
`native/host/PERSONALITY.md`. Never move, delete, replace or rewrite it.

## Release path

`main` is the only live branch. The owner also pushes to it from a laptop.

1. Queue the change with `john_workflow`, `action=delegate` and
   `repo_mode=john_self`. Follow `john-coding-router` for worker planning and
   owner approval before non-trivial edits in the isolated clone of `origin/main`.
2. Every code change adds a regression test. Removing existing assertions is
   rejected. If the owner wants old behavior dropped, use `action=plan` and
   their explicit approval.
3. The supervisor runs the full tests, `secret_guard` and John's audit. A
   failure leaves `main` untouched.
4. The supervisor pushes to `main` without force. If the owner pushed first, it
   rebases the candidate, then tests and audits it again, at most twice. It
   stops on a conflict and keeps both sides. Then cancel that job and delegate
   the request again so it starts from the new `main`.
5. GitHub Actions tests again and the VPS deployer activates the release. It
   rolls back on failed health checks and tells the owner the result.

## Rules

- Do not commit or push this repository from chat, and do not edit the active
  release directory, symlinks or deploy-managed configuration.
- When the owner says "push", check the task status and explain or resume the
  existing job. Never start a duplicate.
- Report tests, push and activation separately. A push is not an activation.
- Never commit `.env`, API keys, SSH keys or private runtime databases.
- For an explicitly requested manual plan, use
  [the plan template](references/plan-template.md).
