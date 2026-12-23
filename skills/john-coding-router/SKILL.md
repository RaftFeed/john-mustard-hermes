---
name: john-coding-router
description: Single coding router for authenticated owner DM requests. Enforces the 4-step pre-action gate and routes BOTH John self-updates (repo_mode='john_self') and external VPS repository coding (repo_mode='vps_repo') through john_workflow async sandboxed jobs.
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
3. **Route cleanly through `john_workflow` (Route A vs Route B below).**
   - **Lightweight WA pre-plan discovery:** For multi-file or ambiguous
     features, ask 1-2 short batches of focused questions in owner DM before
     planning or queuing. Small clear bugfixes skip straight to plan/queue.
4. **Verify real behavior before reporting done.** Never claim success from
   worker prose alone. Check tests, diff and release evidence internally.
   Answer status questions in a sentence or two. Say what changed and what
   remains uncertain. Save technical details for explicit requests or actions.

## Route A — John's Own Repository (`repo_mode='john_self'`)

Hand off **exclusively** to `john-self-update` via `john_workflow`:

- Check `john_workflow status` (`recent=true` when referencing finished jobs)
  first.
- Write a concrete plan with code-read evidence (`file:line` or symbol +
  observed current behavior) and call `john_workflow plan` (`repo_mode='john_self'`,
  default).
- Wait for owner `acc <task_id> <sha12>` (or 1-word shortcut `acc`/`gas`/`lanjut`
  when unambiguous). Tier 1 in-plan candidates publish after verification;
  Tier 2 changes (`tools.py`, `schemas.py`, `store.py`, non-router/non-self-update
  `skills/`, `native/personal_wa/`, `native/model_tiers.json`,
  `native/scripts/bridge_resilience.py`, `native/scripts/pair_*.py`,
  `native/host/HEARTBEAT.md`, or explicitly planned existing test files) always
  require owner `setujui <task_id> <sha12>`.
- **Opt-in Fresh Zero-Memory Judge:** Pass `judge=true` to `john_workflow plan` /
  `start` **ONLY** when Lord Rafid explicitly asks for `loop-judge` (e.g.,
  `"pake loop judge ya"` / `"/loop-judge"`). Default is always `false`.
- Never edit John's repo, `hermes-source`, live `config.yaml`, or managed
  skills directly from chat/terminal. Never push directly to `main` or run
  manual `deploy_host.py` units.
- Never cancel a job when the owner only asks a question about it; answer the
  question first and cancel only on explicit `batal <id>` or confirmation.

## Route B — Other Repositories / Projects on the VPS (`repo_mode='vps_repo'`)

Route multi-file or substantive coding tasks on allowed VPS repositories
(`~/projects`, `~/repos`, `~/workspace`, `~/work`, `~/apps`, or `JOHN_VPS_REPOS_ROOTS`)
through **`john_workflow` async jobs** so WhatsApp stays responsive and workers
run isolated in `systemd-run --user` + `bwrap` with read-only `.git`:

- **Forbidden:** Do NOT run blocking foreground `codex`/`agy` shell loops or
  raw multi-file Hermes edit loops from chat for VPS repository coding.
- Check `john_workflow status` first so you never spawn competing writers on
  the same repository (each `repo_key` is serialized; distinct repos run
  concurrently up to `max_concurrent_workers=3`).
- Queue work via `john_workflow`:
  - **Direct clear task:** `john_workflow start` with `repo_mode='vps_repo'`,
    `repo_path='<abs path>'`, optional `test_cmd='<offline test cmd>'`, and
    optional `engine='codex'|'agy'`.
  - **Larger feature needing review first:** `john_workflow plan` with
    `repo_mode='vps_repo'`, `repo_path='<abs path>'`, concise Markdown plan,
    optional `scope` and `test_cmd`, then run once owner replies `acc`/`gas`.
  - **Opt-in Fresh Zero-Memory Judge:** Pass `judge=true` **ONLY** when
    Lord Rafid explicitly requests `loop-judge`. Default is `false`.
- Verified changes remain local in the VPS repository; `vps_repo` jobs NEVER
  auto-push or trigger John's self-update publish/deploy path.
- Never point `vps_repo` at `/`, system directories, `~/.ssh`, `~/.codex`,
  `~/.gemini`, `HERMES_HOME`, John's install root, or `john-mustard-hermes`.
