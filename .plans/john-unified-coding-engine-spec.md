# Spec: Option 3 — Unified Async Coding Engine (Route A + Route B) & Core Anti-Loop Hardening

## 1. Goals & Hard Invariants

- Unify **Route A** (`repo_mode='john_self'`) and **Route B** (`repo_mode='vps_repo'`) inside `john_workflow` with asynchronous background execution (`systemd-run --user` + `bwrap`), per-repo serial safety, cross-repo concurrency (`max_concurrent_workers=3`), opt-in Fresh Zero-Memory Judge, and concise 1–2 line WhatsApp notices.
- Fix all 5 core root causes of broken/looping tasks across Route A, Route B, and chat.
- Strict invariants (must NEVER be violated):
  - Zero npm dependencies (ADR 001); Python stdlib only.
  - Do NOT touch any of the 6 frozen files (`PERSONALITY.md`, `SECRETARY_RULES.md`, `SOUL.md`, `agenda.py`, `jobs.py`, `quick_lists.py`).
  - Keep `agent.max_turns: 96` in `native/scripts/owner_approvals.py` unchanged (preserves `test_owner_approvals.py`).
  - Keep `skills/john-delegate-opencode/SKILL.md` present (required by `deploy_host.py:43`).
  - Preserve Route A self-update security boundary (`workflow_scope.py`, `self_update_gate.py`, `take_approval()` / `publish()` strictly limited to `repo_mode='john_self'`). Never auto-push external VPS repos.
  - Never weaken or delete existing test assertions.
  - Keep strict explicit owner-DM command gating (no unsolicited auto-patching).

## 2. Approved Defaults

- **A (VPS workspace roots):** Env `JOHN_VPS_REPOS_ROOTS` (`os.pathsep`-separated) or default `~/projects`, `~/repos`, `~/workspace`, `~/work`, `~/apps`. Hard-block `/`, `/etc`, `/usr`, `/var`, `/root`, `/bin`, `/sbin`, `~/.ssh`, `~/.codex`, `~/.gemini`, `HERMES_HOME`, John's install root, and any repo whose git `origin` points to `RaftFeed/john-mustard-hermes.git`.
- **B (`vps_repo` git policy):** `.git` mounted `--ro-bind` during worker execution (worker cannot push, reset, or rewrite history). Verified changes stay in the local repo; never auto-push.
- **C (Concurrency):** `max_concurrent_workers: 3` in `native/model_tiers.json` under `john.workflow` (strictly 1 writer per `repo_key`, parallel across distinct `repo_key`s).
- **D (`vps_repo` approvals):** Explicit owner DM can run `vps_repo` directly via `start` (async, no John restart, no push) or via `plan` + `acc`/`gas`/`lanjut` when planning larger features.

## 3. Phase 1 — Fix 4 Route A Core Bugs

### 3.1 New-Feature `regression()` Fix (`native/scripts/workflow_sandbox.py`)
- In `regression()`, on `revision == base`, for Python (`native`):
  - Accept `receipt['exit'] != 0` matching `^(?:FAIL|ERROR): ` (covering `ImportError`, `ModuleNotFoundError`, `AttributeError` when a new test tests a brand-new module/function/method on `base`).
  - Explicitly reject `SyntaxError` or `IndentationError` on `base` so broken test syntax cannot masquerade as a baseline reproduction.
- On `HEAD`, still require `receipt['exit'] == 0` and `^test.* \.\.\. ok$` (Node: `^# pass [1-9]\d*$`).

### 3.2 Self-Healing `safe_local_retry` for Sandboxed Codex/Agy (`native/plugins/john/workflow_verify.py`)
- Preserve existing `safe_local_retry` behavior (read-only OpenCode check when `sha == base`).
- Additionally, after `run_checks()` and `passed` are computed, set `receipt['safe_local_retry'] = True` for sandboxed local-commit workers when ALL hold:
  - `branch == 'main'`
  - `not dirty` and `clean`
  - `remote[0] == base == final_remote[0]`
  - `not remote_branch`
  - `not receipt['uncertain_effects']`
  - `(work / '.git/john-hooks').is_dir()`
  - `not passed`
- This allows attempt 2 to self-heal using `revision.md` + `verify-failure.log` instead of dying immediately to `blocked`.

### 3.3 Codex/Agy Watchdog Progress Fix (`native/plugins/john/workflow_supervisor.py`)
- In `tick()`, refresh `last_progress = time.time()` whenever `git_changed` OR `evidence.get('unique_observations', 0) > prior.get('unique_observations', 0)` (in addition to `event_progress_at`), fixing false stalls caused by Codex JSONL events lacking a `timestamp` field.

## 4. Phase 2 — Unified Multi-Repo Engine (`john_self` + `vps_repo`)

### 4.1 VPS Repo Boundary Validator (`native/plugins/john/workflow_repo.py` — new module)
- `validate_vps_repo(repo_path, *, home=None, allowed_roots=None, install_root=None) -> Path`:
  - Resolves path strictly, rejects empty/non-directory/symlink-escape paths.
  - Hard deny-list (fail closed): `/`, `/etc`, `/usr`, `/var`, `/root`, `/bin`, `/sbin`, `~/.ssh`, `~/.codex`, `~/.gemini`, `home` (if provided), `install_root` (if provided), and any git repo whose `remote.origin.url` points to `RaftFeed/john-mustard-hermes` (must use `repo_mode='john_self'`).
  - Enforces membership inside `allowed_roots` (from `allowed_roots` arg, `JOHN_VPS_REPOS_ROOTS` env, or default `~/projects`, `~/repos`, `~/workspace`, `~/work`, `~/apps`).
  - Raises `ValueError` with plain Indonesian explanation on violation.
- `repo_key_for(repo_mode, repo_path='') -> str`:
  - Returns `'john_self'` for `'john_self'`, or `'vps:' + hashlib.sha256(str(Path(repo_path).resolve()).encode()).hexdigest()[:16]` for `'vps_repo'`.
- `validate_test_cmd(test_cmd) -> str`:
  - Allows empty string or single-line command <= 300 chars with no control chars / null bytes / destructive patterns (`rm -rf /`, `sudo `, `git push`, `systemctl`, `curl | sh`, `wget | sh`).

### 4.2 Unified Queue & Per-Repo Scheduling (`native/plugins/john/workflow.py`)
- Defensive `ALTER TABLE` migration in `_migrate_workflow_columns()` (preserving `_migrate_judge_columns` behavior) adding to `john_workflow`:
  - `repo_mode TEXT NOT NULL DEFAULT 'john_self'`
  - `repo_path TEXT NOT NULL DEFAULT ''`
  - `repo_key TEXT NOT NULL DEFAULT 'john_self'`
  - `test_cmd TEXT NOT NULL DEFAULT ''`
  - `engine TEXT NOT NULL DEFAULT ''`
- Extend `enqueue(...)` and `plan(...)` with optional keyword params `repo_mode='john_self'`, `repo_path=''`, `test_cmd=''`, `engine=''`, `allowed_roots=None`:
  - Validate `repo_mode in {'john_self', 'vps_repo'}` and `engine in {'', 'codex', 'agy', 'opencode'}`.
  - For `repo_mode='vps_repo'`: validate `repo_path` via `validate_vps_repo`, validate `test_cmd` via `validate_test_cmd`, compute `repo_key = repo_key_for('vps_repo', resolved)`.
  - For `plan(..., repo_mode='vps_repo')`: skip John's 8-section/scope allowlist pre-flight (`plan_problems`), require `40 <= len(text) <= 12000`, store `scope` as JSON list (`scope_paths(scope)` if non-empty else `[]`).
- Update `claim(self, *, max_concurrent=None)`:
  - Count active rows (`state IN ('starting','running','judging','publishing','deploying')`). When `max_concurrent is not None` and `active >= max_concurrent`, return `None`.
  - Compute per-`repo_key` head: earliest row with `state NOT IN ('completed','cancelled','awaiting_plan')` per distinct `repo_key`, ordered by `sequence`.
  - Select the earliest `repo_key` head whose `state == 'queued'` (strictly serial within 1 `repo_key`, parallel across distinct `repo_key`s!).
- Scope `_head(self, repo_mode='john_self')` so `take_approval()` and `_record_result()` strictly process `repo_mode = 'john_self'` only (`vps_repo` NEVER enters John's self-update publish/deploy path).
- Update `summary(self, row, max_attempts=None)`:
  - Include `'repo_mode'`, `'repo_path'`, `'repo_name'` (basename of `repo_path` or `'john-mustard-hermes'`), `'test_cmd'`, `'engine'`.
  - Head-of-line deadlock detection: if `state == 'queued'` and an earlier row with the same `repo_key` is in `{'blocked', 'interrupted'}`, set `blocker = f"Antrean tertahan di belakang {earlier['task_id']} ({STATE_LABELS.get(earlier['state'], earlier['state'])})"` and `next_action = f"Selesaikan/batalkan {earlier['task_id']} dulu (batal {earlier['task_id']} atau resume {earlier['task_id']})"`.

### 4.3 VPS Repo Sandbox & `vps_judge_loop.py` Fixes (`native/scripts/workflow_sandbox.py`, `native/scripts/vps_judge_loop.py`)
- In `workflow_sandbox.py`:
  - Add `build_vps_worker_args(repo, task_root, argv, *, home_dir=None, install_root=None)` and `build_vps_judge_args(repo, task_root, argv, *, home_dir=None, install_root=None, round_num=1)`:
    - Share `sandbox()`, dynamic Node, RO pinned Python + workspace, RO `worker_skills`, fresh per-task/per-round state dirs, `PYTHONDONTWRITEBYTECODE=1`.
    - Implementer: `--bind <repo>` (RW), `--ro-bind <repo>/.git` (RO when `.git` exists), `--ro-bind <task_root>/task.md`, `--ro-bind <task_root>/steering.json`.
    - Judge: `--ro-bind <repo>` (full RO), `--ro-bind <task_root>/judge-task.md`.
  - Add `build_vps_test_args(repo, home, test_cmd, *, install_root=None)` to run `test_cmd` inside offline `bwrap` (NO `--share-net`, dynamic Node + pinned Python in `PATH`, `PYTHONDONTWRITEBYTECODE=1`, `--chdir <repo>`, `/bin/sh -c <test_cmd>`).
  - Support CLI modes `--vps-worker <repo> <task_root> <attempt> <argv...>` and `--vps-judge <repo> <task_root> <attempt> <round_num> <argv...>` in `__main__`.
- In `native/scripts/vps_judge_loop.py`:
  - Update `_engine_argv(engine, model, repo, prompt_file, *, sandbox_mode='implementer')`:
    - For `codex` implementer (`sandbox_mode == 'implementer'`): include `'--full-auto'`.
    - For `codex` judge inside `bwrap` (`sandbox_mode == 'judge_bwrap'`): include `'--dangerously-bypass-approvals-and-sandbox'`.
  - In `build_judge_bwrap_argv`: add `'--setenv', 'PYTHONDONTWRITEBYTECODE', '1'`.
  - In `run_loop`: pass `sandbox_mode='implementer'` for implementer and `sandbox_mode='judge_bwrap' if use_bwrap else 'judge'` for judge.

### 4.4 Unified Supervisor, Tool, Notice & Policy (`workflow_supervisor.py`, `workflow_tool.py`, `workflow_notice.py`, `model_tiers.json`)
- **`workflow_supervisor.py`:**
  - `launch()` and `launch_judge()`: respect per-job `row['engine']` override if non-empty. Branch cleanly on `row.get('repo_mode', 'john_self') == 'vps_repo'` (use `Path(row['repo_path'])` directly, no John clone/gate install, tailored VPS repo contract, invoke `workflow_sandbox.py --vps-worker` / `--vps-judge` with `StandardError=append:`).
  - `workspace_evidence(root, row)`: inspect `Path(row['repo_path'])` for `vps_repo` (handle non-git dirs gracefully too).
  - `run_vps_test(repo, test_cmd, home, timeout)`: helper invoking `build_vps_test_args` (easily mockable in unit tests) returning `(exit_code, output)`.
  - `settle_vps_job(workflow, home, root, row, settings)`:
    - Verify `worker-ok-<attempt>` marker & steering unchanged.
    - Collect bounded `git status --porcelain` & `git diff --stat` into `evidence` (`files`, `diff_stat`, `worker_stopped=True`, `uncertain_effects=False`).
    - If `test_cmd`: run `run_vps_test(...)`; on non-zero exit write tail to `verify-failure.log`. If failed and `row['attempt'] < settings['max_attempts']`: write sanitized `revision.md` and transition to `('queued', 'alternate_model_reconciled')`; else transition to `('blocked', 'verification_tests_failed')`.
    - If tests pass (or no `test_cmd`) and `row['judge']`: enter `judging` (`judge_review`) and launch `launch_judge` (same round loop as Route A).
    - If tests pass and not `judge`: set `acceptance_verified=True` and call `workflow.finish(row['task_id'], evidence)` (`completed`, `verified`). Never calls `offer()` or `publish()`.
  - `settle_judge()`: when `verdict_approved(verdict)` and `repo_mode == 'vps_repo'`, set `acceptance_verified=True`, `uncertain_effects=False`, update `judge_findings`/`evidence` directly, and call `workflow.finish(row['task_id'], evidence)` without calling `offer()`/`publish()`.
  - `tick()`: dispatch `settle_vps_job` for `vps_repo` rows and `automatic_settle` for `john_self` rows; claim jobs in a loop using `workflow.claim(max_concurrent=int(settings.get('max_concurrent_workers', 3)))`.
- **`workflow_tool.py`:**
  - Extend `SCHEMA` properties with optional `repo_mode` (`enum: ['john_self', 'vps_repo']`), `repo_path` (`string`), `test_cmd` (`string`), `engine` (`enum: ['codex', 'agy']`).
  - Pass them through in `plan` and `start` actions. Update `SCHEMA['description']` to cover both `john_self` and `vps_repo`.
- **`workflow_notice.py`:**
  - Include `repo_mode` and `repo_name` in `payload_from_summary()`.
  - Keep `vps_repo` `completed`/`blocked` notices concise 1–2 human lines mentioning `repo_name` without `Job | SHA` footer.
- **`native/model_tiers.json`:**
  - Add `"max_concurrent_workers": 3` under `"john.workflow"`.

## 5. Phase 3 — Chat Core Anti-Loop Circuit Breaker & Skill Hygiene

### 5.1 Deterministic Tool-Loop Circuit Breaker (`native/plugins/john/loop_guard.py` — new module + `__init__.py`)
- `LoopGuard(max_consecutive_errors=3, max_consecutive_repeats=4, window_seconds=60.0, max_sessions=256, clock=time.monotonic)`:
  - `canonical_key(tool_name, args) -> tuple[str, str]` (sorted JSON SHA-256).
  - `check_before(session_key, tool_name, args) -> dict | None`: returns `{'ok': False, 'loop_breaker': True, 'error': '...'}` when identical call hit `max_consecutive_errors` consecutive failures or `max_consecutive_repeats` consecutive calls within `window_seconds`.
  - `record_after(session_key, tool_name, args, *, is_error: bool)`: increments streak or resets on different `(tool_name, args_hash)` or expired window; prunes oldest session above `max_sessions`.
  - `is_error_result(result) -> bool`: detects JSON `{"ok": false}` / `{"error": ...}` / `{"success": false}` / raised exceptions.
- `install_loop_guard()`: idempotently wraps `tools.registry.registry.dispatch` if available in runtime (safe no-op if unavailable), keying by `HERMES_SESSION_CHAT_ID` + `HERMES_SESSION_USER_ID`.
- Register `install_loop_guard()` in `native/plugins/john/__init__.py`.

### 5.2 Skill & Doc Hygiene
- `skills/john-coding-router/SKILL.md`: route BOTH Route A (`repo_mode='john_self'`) and Route B (`repo_mode='vps_repo'`) through `john_workflow` async jobs; forbid blocking foreground `codex`/`agy` shell loops for multi-file VPS coding.
- `skills/john-delegate-opencode/SKILL.md`: preserve file (for `deploy_host.py:43`), simplify to clean redirect to `john-coding-router` / `john_workflow`.
- `native/host/OPERATIONAL.md`: update stale OpenCode-only references to unified Codex/Agy async workflow.

## 6. Acceptance Tests & Verification

- New `native/tests/test_workflow_unified_engine.py`:
  1. `regression()` accepts `ERROR:` (`ImportError`/`AttributeError`) on `base` and rejects `SyntaxError` on `base`.
  2. `safe_local_retry` enabled for sandboxed local-commit test failures and triggers auto-retry with `revision.md`.
  3. Watchdog `tick()` does not kill active Codex worker when `unique_observations` increments with `event_progress_at == 0`.
  4. Multi-repo concurrency: `vps_repo` claims while `john_self` is running/blocked; 2 jobs on same `repo_key` remain serial; `max_concurrent_workers` enforced; `summary()` surfaces head-of-line blocked job warning.
  5. `validate_vps_repo()` blocks `/`, `~/.ssh`, `HERMES_HOME`, install root, and `john-mustard-hermes.git` on `vps_repo`, and accepts valid repo inside `allowed_roots`.
  6. Full `vps_repo` lifecycle (`start` -> `running` -> failing `test_cmd` -> retry -> pass -> opt-in `judge` -> `completed`), never enters `take_approval()` or `publish()`.
  7. `LoopGuard`: 3 consecutive identical errors and 4 consecutive identical calls trigger `loop_breaker=True`; distinct calls reset and pass.
- Update `native/tests/test_vps_judge_loop.py` for `--full-auto`, `--dangerously-bypass-approvals-and-sandbox` (bwrap judge), and `PYTHONDONTWRITEBYTECODE=1`.
- Verification commands (must pass with 0 failures/errors):
  - `npm test` (42 pass, 0 fail, 1 skip)
  - PowerShell: `$env:PYTHONPATH='native/tests'; python -m unittest native/tests/test_workflow_dm.py native/tests/test_workflow_judge.py native/tests/test_workflow_notice_relay.py native/tests/test_workflow_plan.py native/tests/test_workflow_approval.py native/tests/test_workflow_core_review.py native/tests/test_workflow_multi_engine_unit.py native/tests/test_vps_judge_loop.py native/tests/test_workflow_unified_engine.py`
