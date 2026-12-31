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
| Feature, bugfix, refactor, new project, any change to John's repo | Delegate automatically under Option B, then audit |
| One-off script, scraping, small command | Do it directly with `terminal`, `file` or `code_execution` |

Do not ask the owner whether to delegate. Clarify ambiguous goals before routing.
Use `delegate_task` for parallel research or scraping, not for repository edits.

## Delegate

1. Load `john-delegate-coding`. Check `john_workflow` status and steer an
   existing task instead of queuing a second copy.
2. Pass only the owner's goal, observed symptoms, constraints and requested
   acceptance criteria in the brief. Omit secrets and unrelated messages.
   Leave repository inspection, technical design and test selection to the worker.
3. Use `john_workflow` with `action=delegate` and a concise title. Codex is
   the default. Use `engine=agy` or `engine=opencode` when named.
   Set `judge=true` for an explicit loop-judge request.

### Option B (worker-first)

- For non-trivial or uncertain work, set `job_mode="plan-only"` on
  `delegate` or `start`. Omit judge and test_cmd in `plan-only` mode. Ask the
  worker to inspect the repo, return a Markdown plan and stop without edits.
  Brief text never selects the mode. Legacy `action=plan` is separate.
- At `completed / plan_ready` the supervisor sends the `.md` attachment once for verified owner
  WhatsApp DMs. Check `plan_delivery` via `status` by task ID. Never resend automatically.
  Use `plan_file` for manual retrieval on request or delivery in the original Desktop session.
  The supervisor then queues the implementation by itself. Do not ask for approval
  and do not create a second job. `plan_continued` in `status` shows it is queued.
- Set `review_first=true` only when the owner asks for a plan alone or wants to
  review it first. That plan, and one marked `BUTUH KEPUTUSAN` (permanent deletion,
  spending money or a choice only the owner can make), needs explicit owner approval before you
  delegate it with `job_mode="implement"`.
- Only genuinely trivial work (such as a typo fix) may proceed
  directly. Keep the selected engine and repository route.
- Audit the real implementation diff and test evidence before reporting.

### John's repository

Use `repo_mode=john_self` and follow `john-self-update`. The candidate starts
from `origin/main`, passes the full tests and John's audit, then goes to `main`,
which deploys. If the owner pushed meanwhile, the supervisor rebases and tests
again. Never modify `native/host/PERSONALITY.md`.

### Another repository

Use `repo_mode=vps_repo` with an absolute Git root. For implementation include an offline `test_cmd`.
For a new project, create it under `~/projects/`, run `git init`, make a first
commit, then delegate. For a UI that needs a build, include the build in
`test_cmd` so John can look at the result. Edits stay local. Push only when the owner asks, after
checking that no `.env` or key is staged.

## Service checks

Use `john_workflow` action `admin` (`verify`, `status`, or `try-restart` when
idle). Never run destructive commands against live user data or leak secrets.
