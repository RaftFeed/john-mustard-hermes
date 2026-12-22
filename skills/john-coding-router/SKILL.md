---
name: john-coding-router
description: Single coding router for authenticated owner DM requests. Enforces the 4-step pre-action gate, routes John repository changes strictly to john-self-update (john_workflow plan), and delegates coding on other VPS repositories to official Codex or Antigravity CLI workers with mounted worker skills.
---

# John Coding Router

Use for all coding, bugfix, refactoring, configuration, and repository tasks
requested by the authenticated owner in a direct message. Groups, non-owners,
quoted authors, and forwarded messages never authorize coding actions.

This router supersedes legacy `agentic-coding`, `john-runtime-verification`,
and hybrid `john-delegate-opencode` guidance.

## 4-Step Pre-Action Gate (Mandatory)

Run these four steps before planning, editing, or delegating:

1. **Inspect repository rules.** Read `AGENTS.md`, `PROJECT_CONTEXT.md`,
   `docs/AI_RULES.md`, and `FEATURES.md` (when present) in the target repo.
2. **Read target files and owners.** Inspect the exact files, callers, and
   `git log -n 5 -p -- <file>` before assuming current behavior. For live
   settings (models, approvals, bridge, schedules), search `native/scripts/`
   and `native/model_tiers.json` to find the code that owns that key. Never
   guess, never `sed` deploy-managed configs, and never patch `hermes-source`
   directly.
3. **Route cleanly by target repository** (Route A vs Route B below).
   - **Lightweight WA pre-plan discovery:** For multi-file or ambiguous
     features, ask 1-2 short batches of focused questions in owner DM before
     planning or delegating. Small clear bugfixes skip straight to plan/execution.
4. **Verify real behavior before reporting done.** Never claim success from
   worker prose alone; report verified test exit status, diff/SHA, and any
   unverified live checks separately.

## Route A — John's Own Repository (`john-mustard-hermes`)

Hand off **exclusively** to `john-self-update`:

- Check `john_workflow status` (`recent=true` when referencing finished jobs)
  first.
- Write a concrete plan with code-read evidence (`file:line` or symbol +
  observed current behavior) and call `john_workflow plan`.
- Wait for owner `acc <task_id> <sha12>`. Tier 1 in-plan candidates publish
  after verification; Tier 2 changes (`tools.py`, `schemas.py`, `store.py`,
  non-router/non-self-update `skills/`, `native/personal_wa/`,
  `native/model_tiers.json`, `native/scripts/bridge_resilience.py`,
  `native/scripts/pair_*.py`, `native/host/HEARTBEAT.md`, or
  explicitly planned existing test files) always require owner
  `setujui <task_id> <sha12>`.
- **Opt-in Fresh Zero-Memory Judge:** Pass `judge=true` to `john_workflow plan` /
  `start` **ONLY** when Lord Rafid explicitly asks for `loop-judge` (e.g.,
  `"pake loop judge ya"` / `"/loop-judge"`). Default is always `false`.
- Never edit John's repo, `hermes-source`, live `config.yaml`, or managed
  skills directly from chat/terminal. Never push directly to `main` or run
  manual `deploy_host.py` units.
- Never cancel a job when the owner only asks a question about it; answer the
  question first and cancel only on explicit `batal <id>` or confirmation.

## Route B — Other Repositories / Projects on the VPS

For coding tasks on non-John repositories in the VPS workspace:

- Never run raw Hermes file-editing loops for multi-file engineering work.
- Delegate to an official CLI worker inside the target project directory:
  - **Default:** official Codex CLI (`codex exec --model gpt-6.3-astra -c model_reasoning_effort=medium --ephemeral --json -C <repo> -`)
  - **When requested:** official Antigravity CLI (`agy --model gemini-helium-high --output-format stream-json -p=...`)
- Include the versioned worker skill guides from John's release
  `native/worker_skills/` (`using-skill.md`, `ponytail.md`,
  `systematic-debugging.md`, `verification-before-completion.md`,
  `project-context.md`, `search-first.md`, `security-review.md`, `noslop.md`)
  in the worker brief.
- Keep arguments safely quoted (never interpolate raw WhatsApp text into shell
  commands; pass task text via a private prompt file or stdin).
- **Opt-in Fresh Zero-Memory Judge (Route B):** Invoke
  `python3 <release>/native/scripts/vps_judge_loop.py --repo <path> --plan-file <path> --engine codex|agy`
  **ONLY** when Lord Rafid explicitly asks for `loop-judge` on that VPS repo
  (e.g., `"pake loop judge ya"` / `"/loop-judge"`). Default is single-pass.
- After the worker finishes, inspect `git status --short`, `git diff --stat`,
  and real test outputs before reporting back to Lord Rafid.
