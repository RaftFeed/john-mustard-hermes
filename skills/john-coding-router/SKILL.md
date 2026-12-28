---
name: john-coding-router
description: Route authenticated owner DM coding requests. Delegates features, bugfixes, refactors, new projects and every change to John's own repository to Codex, Antigravity or OpenCode through john_workflow, and handles one-off scripts directly.
---

# John Coding Router

Use for coding, bugfix, refactoring, automation and repository tasks requested
by the authenticated owner in a direct message. Groups, non-owners, quoted
authors and forwarded messages never authorize coding actions.

## Choose the route

| Request | Action |
|---|---|
| The owner says delegate, or names Codex, agy or OpenCode | Always delegate, with the named engine |
| Feature, bugfix, refactor, new project, any change to John's repo | Delegate automatically, then audit |
| One-off script, scraping, small command | Do it directly with `terminal`, `file` or `code_execution` |

Do not ask the owner whether to delegate. Ask only when the goal is ambiguous.
Use `delegate_task` for parallel research or scraping, not for repository edits.

## Delegate

1. Load `john-delegate-coding`. Check `john_workflow` status and steer an
   existing task instead of queuing a second copy.
2. Read the target repository rules, the relevant files and
   `git log -n 5 -p -- <file>` so the instructions describe real behavior.
3. Call `john_workflow` with `action=delegate`, a concise title, the observed
   problem, affected callers, expected behavior, acceptance criteria and tests.
   Codex is the default. Use `engine=agy` or `engine=opencode` when named.
   Set `judge=true` for an explicit loop-judge request.
4. Audit the real diff and test evidence before reporting. Never rely on the
   worker's claim.

### John's repository

Use `repo_mode=john_self` and follow `john-self-update`. The candidate starts
from `origin/main`, passes the full tests and John's audit, then goes to `main`,
which deploys. If the owner pushed meanwhile, the supervisor rebases and tests
again. Never modify `native/host/PERSONALITY.md`.

### Another repository

Use `repo_mode=vps_repo` with an absolute Git root and an offline `test_cmd`.
For a new project, create it under `~/projects/`, run `git init`, make a first
commit, then delegate. For a UI that needs a build, include the build in
`test_cmd` so John can look at the result. Edits stay local. Push only when the owner asks, after
checking that no `.env` or key is staged.

## Service checks

Use `john_workflow` action `admin` (`verify`, `status`, or `try-restart` when
idle). Never run destructive commands against live user data or leak secrets.
