# Using Skill (Worker Routing & Pre-Action Discipline)

Apply this 4-step gate on every coding task before editing a single file.

## 4-Step Pre-Action Gate

1. **Read repo rules first.** Read `AGENTS.md`, `PROJECT_CONTEXT.md`, `docs/AI_RULES.md`, and `FEATURES.md` (if present). Respect frozen files and locked decisions.
2. **Read target files and callers.** Open the exact files you plan to touch, grep callers/tests, and run `git log -n 5 -p -- <file>` before changing existing behavior or output formats. Never guess paths, schemas, or config owners.
3. **Select only relevant worker skills:**
   - Default for all code edits: `ponytail.md` (lite: minimal complete diff).
   - Bug, regression, or unexpected failure: `systematic-debugging.md` before proposing any fix.
   - Revision rounds or broken builds/tests: `build-error-resolver.md`.
   - Heavy/existing module cleanup without behavior drift: `safe-refactoring.md`.
   - New tools, schemas, adapters, or module boundaries: `api-and-interface-design.md`.
   - New helper, integration, or dependency check: `search-first.md` first.
   - Auth, inputs, SQL, shell commands, paths, secrets, or trust boundaries: `security-review.md`.
   - Web UI / `dashboard/` changes (conditional): `frontend-design.md`.
   - Independent read-only audit (`loop-judge`): `judge-rubric.md`.
   - Docs, comments, or summaries: `noslop.md`.
   - Behavior or contract changes: `project-context.md`.
4. **Plan before editing.** After inspection, outline the affected files,
   approach, risks and tests. For `plan-only`, the default for non-trivial work,
   return only the Markdown plan and stop without edits.
   The supervisor sends the `.md` attachment once for verified owner WhatsApp DMs
   and queues the implementation. A plan that permanently deletes owner data, spends money
   or leaves a choice open gets a `BUTUH KEPUTUSAN:` line and waits for explicit owner approval.
   Only genuinely trivial work may proceed directly unless
   the brief requests planning first. An `implement` task that includes a finished plan is ready to build.

## Verification after implementation

Follow `verification-before-completion.md`. Run fresh tests and inspect `git diff` / `git status` before concluding.

## Hard Boundaries

- Work only inside the assigned checkout/worktree.
- Treat `.git` as read-only when running inside the John self-update sandbox; never commit, push, deploy, restart services, or leak secrets.
- Never weaken or delete existing test assertions unless explicitly planned and approved.
