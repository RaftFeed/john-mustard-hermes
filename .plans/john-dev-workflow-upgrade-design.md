# John Mustard Dev Workflow Upgrade Design (Approach 3)

- **Date:** 2026-12-22 WIB
- **Status:** Approved Design (Ready for Implementation)
- **Target Runtime:** `native/` (`john-native` on Hermes) + `skills/`
- **Constraints:** Zero npm dependencies (ADR 001); Python stdlib only; frozen files (`native/plugins/john/frozen.py`) stay untouched; existing `bwrap` sandbox and `acc`/`setujui` safety gates stay intact.

## 1. Intent & Why

Give John Mustard senior-dev workflow parity across both his own repository (**Route A**) and other repositories/apps on the VPS (**Route B**). When Lord Rafid delegates complex features from WhatsApp DM, John should be able to clarify requirements upfront, build cleanly using modular engineering skills, and optionally run a **Fresh Zero-Memory Judge** (`loop-judge`) before publishing or reporting done, without breaking himself or shipping half-wired code.

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- Add **opt-in** Fresh Zero-Memory Judge (`loop-judge`) for both Route A (`workflow_supervisor.py`) and Route B (`native/scripts/vps_judge_loop.py`).
- Add WA-friendly pre-plan discovery (`interview` / `brainstorming` light mode) inside `john-self-update` and `john-coding-router` for big or ambiguous requests.
- Expand `native/worker_skills/` with `safe-refactoring.md`, `api-and-interface-design.md`, `judge-rubric.md`, `build-error-resolver.md`, and `frontend-design.md` (and wire them into `using-skill.md`).
- Selectively expand Tier 2 (`setujui`-gated) scope in `workflow_scope.py` to allow `native/host/HEARTBEAT.md` and `native/scripts/pair_*.py`.

### Non-Goals
- Forcing `loop-judge` on tiny routine fixes or 1-file tweaks (stays strictly opt-in).
- Adding npm or pip dependencies.
- Opening frozen files or core security/workflow/deploy/ingress files to automated workers.
- Porting full `/swarm` multi-agent dashboards onto unattended VPS jobs.

### Anti-Goals
- Weakening `bwrap` isolation or letting Judge workers mutate source files.
- Leaking round numbers, prior verdicts, or Implementer claims into Judge prompts.
- Letting workers commit, push, deploy, or bypass `setujui`/`acc` gates directly.
- Running unbounded Judge loops that burn VPS quota unattended.

## 3. Approaches Considered & Selected

| Approach | Summary | Tradeoff |
|---|---|---|
| **Approach 1** | Supervisor-native opt-in `loop-judge` for Route A + expanded `worker_skills/` + WA pre-plan discovery + selective Tier-2 scope | Tightest surface area, zero extra runner script, but Route B (other VPS repos) stays single-pass |
| **Approach 2** | Expanded `worker_skills/` + WA pre-plan discovery + Tier-2 scope only (no Judge loop) | Cheapest to build, but misses cross-module logic bugs that slip past unit tests |
| **Approach 3 (Selected)** | Everything in Approach 1 **plus** standalone `native/scripts/vps_judge_loop.py` + `frontend-design.md` for Route B | Same opt-in Fresh Judge rigor across John's repo and every other project on the VPS; adds one small stdlib CLI runner |

**Why Approach 3:** Lord Rafid explicitly chose **3** so opt-in `loop-judge` works both when John updates himself (Route A) and when John builds/fixes other projects on the VPS (Route B).

## 4. Detailed Design

### 4.1 Opt-In Route A Loop-Judge (`john_workflow`)
Files: `native/plugins/john/workflow_tool.py`, `native/plugins/john/workflow.py`, `native/scripts/workflow_sandbox.py`, `native/plugins/john/workflow_supervisor.py`, `native/model_tiers.json`.

- **Opt-in trigger:**
  - `john_workflow` `plan` and `start` accept optional boolean `judge` (default `false`).
  - Persist `judge` (plus `judge_round`, `judge_findings`) via defensive SQLite `ALTER TABLE` / column defaults on `john_workflow` and `john_workflow_plans`.
  - When `judge=false`, existing single-pass flow is 100% unchanged.
- **Policy limits (`native/model_tiers.json` under `john.workflow`):**
  - `judge_max_rounds`: `4`
  - `judge_runtime_seconds`: `900`
- **Read-only Judge sandbox (`workflow_sandbox.py`):**
  - Add `build_judge_args(work, argv, *, home_dir=None, install_root=None, round_num=1)`:
    - Mounts `work` **read-only** (`--ro-bind str(work) str(work)`).
    - Uses a fresh per-round ephemeral state dir (`codex-home-judge-<round>` / `agy-state-judge-<round>`) so zero memory carries over across rounds.
    - Mounts `native/worker_skills/` read-only.
    - Mounts `judge-task.md` read-only containing **only** the accepted plan, `judge-rubric.md`, and the required JSON verdict schema (`approved`, `summary`, `findings[]`, `revision_instructions`). No round number, prior findings, or Implementer summary may appear in `judge-task.md`.
- **Supervisor state machine (`workflow_supervisor.py`):**
  - When `judge=true`:
    1. `implementing` -> runs Implementer worker as today.
    2. `verifying` -> runs offline test gate and `workflow_scope` check as today.
    3. `judging` -> launches fresh read-only Judge unit (`worker_unit` / dedicated judge unit name) against verified worktree.
    4. If verdict has `approved == true` and zero `blocker`/`major` findings -> proceed to `awaiting_approval` (or Tier-1 `acc` publish path).
    5. If rejected and `judge_round < judge_max_rounds` -> increment `judge_round`, write revision feedback to `revision.md` for the Implementer (never shown to future Judges), and re-enter `implementing`.
    6. If rejected and `judge_round >= judge_max_rounds` (or malformed verdict after retry) -> mark `blocked` with bounded findings summary for Lord Rafid's `revisi`/`batal`.

### 4.2 Opt-In Route B Judge Runner (`native/scripts/vps_judge_loop.py`)
- Standalone Python stdlib CLI for non-John VPS repositories:
  - Args: `--repo <path> --plan-file <path> --engine codex|agy [--max-rounds 4] [--model <slug>]`
- Spawns Implementer inside `--repo` (with `native/worker_skills/` referenced in prompt file/stdin; safe argv, no shell interpolation).
- Spawns Fresh Zero-Memory Judge every round with:
  - Strictly isolated prompt (plan + repo path + `judge-rubric.md` + JSON verdict schema only; zero round count or history leakage).
  - Read-only `bwrap --ro-bind` around `--repo` when running on Linux with `/usr/bin/bwrap`.
  - Post-Judge `git status --porcelain` mutation check (fails closed if Judge dirtied the repo).
- Loops revisions until `approved == true` (zero `blocker`/`major`) or `--max-rounds` is reached; emits structured JSON summary to stdout.

### 4.3 Expanded `native/worker_skills/`
Add 5 concise Markdown skills mounted read-only into every worker sandbox, and register them in `native/worker_skills/using-skill.md`:
- `safe-refactoring.md`: characterization tests + micro-steps + atomic diffs when modifying heavy modules.
- `api-and-interface-design.md`: clean contracts for new tools, adapters, schemas, and module boundaries.
- `judge-rubric.md`: zero-memory audit rules (`loop-judge` + `ponytail-review`) + strict JSON verdict schema.
- `build-error-resolver.md`: surgical reproduce -> root-cause -> minimal diff -> re-verify repair guidance for revision rounds.
- `frontend-design.md`: intentional layout/typography/anti-slop craft for `dashboard/` or Route B web apps (conditional).

### 4.4 WA Pre-Plan Discovery & Routing
Files: `skills/john-self-update/SKILL.md`, `skills/john-coding-router/SKILL.md`.
- Add lightweight WA discovery (`interview` / `brainstorming` light mode): for multi-file or ambiguous features, John asks 1–2 short batches of focused questions in owner DM before drafting `john_workflow plan`. Small clear bugfixes skip straight to plan.
- Document opt-in Judge triggers (strictly **explicit owner request only**; never auto-triggered on complex builds unless Lord Rafid asks):
  - Route A: pass `judge=true` to `john_workflow plan` / `start` ONLY when Lord Rafid explicitly asks for `loop-judge` (e.g., `"pake loop judge ya"` / `"/loop-judge"`).
  - Route B: invoke `python3 <release>/native/scripts/vps_judge_loop.py ...` ONLY when Lord Rafid explicitly asks for `loop-judge` on another VPS repo.

### 4.5 Selective Tier-2 Scope Expansion (`native/plugins/john/workflow_scope.py`)
- Extend `ALLOWED` to include:
  - `native/host/HEARTBEAT\.md`
  - `native/scripts/pair_[a-z0-9_]+\.py`
- Add `native/host/HEARTBEAT.md` to `REVIEW_FILES` and `native/scripts/pair_` to `REVIEW_PREFIXES` so both are **always Tier 2** (`setujui <task_id> <sha12>` mandatory; never auto-published after `acc`).
- Keep permanently hard-blocked: `frozen.py` files (`PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, `quick_lists.py`), `workflow*.py`, `identity.py`, `wa_hooks.py`, `inbound.py`, `locks.py`, `pending_action.py`, `local_machine.py`, `self_update_gate.py`, `deploy_host.py`, CI, and `native/worker_skills/`.

## 5. Verification & Acceptance Criteria

- `judge=false` (default) preserves existing `john_workflow` behavior verbatim.
- `judge=true` transitions cleanly through `implementing -> verifying -> judging -> approved`, `-> revising -> implementing` (on `blocker`/`major`), and `-> blocked` (when `judge_max_rounds` exhausted).
- Zero-leakage test asserts `judge-task.md` contains no round numbers, prior findings, or Implementer summary text.
- Sandbox test asserts `build_judge_args` mounts `work` read-only (`--ro-bind`) and assigns fresh per-round Judge state dir.
- `vps_judge_loop.py` unit test with mocked CLI covers approve-on-round-1, revise-then-approve, max-rounds stop, and post-Judge mutation guard failure.
- `workflow_scope.py` tests assert `native/host/HEARTBEAT.md` and `native/scripts/pair_email.py` are allowed as Tier 2 (`is_review_path == True`), while frozen/workflow/deploy/non-`pair_` scripts stay hard-blocked.
- `npm test` and affected `native/tests/test_workflow*.py`, `test_self_update_gate.py`, `test_frozen_files.py` pass in isolation.
- All frozen files remain untouched.

## 6. Calls Made by Architect (For Owner Check)

- **Default `judge_max_rounds = 4`** in `model_tiers.json` (bounds unattended VPS quota while still allowing thorough revision cycles).
- **Opt-in `judge=false` default** keeps routine fixes fast and avoids unnecessary Judge calls.
- **Route B read-only guard** uses `bwrap --ro-bind` when available on Linux plus a post-Judge `git status --porcelain` check to fail closed if a Judge ever modifies files.
- **Tier-2 script pattern** limited strictly to `native/scripts/pair_*.py` (not all of `native/scripts/`) so deployment, gate, and sandbox scripts remain protected.
