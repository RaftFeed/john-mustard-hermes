# John Jarvis Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the already written Jarvis owner profile live, with one release line (`main`) shared by John and the owner's manual coding.

**Architecture:** Keep the existing `john_workflow` path (isolated clone, VPS tests, John audit, plain push to `main`, Actions, deploy, rollback) and delete the parallel `evolution` path from `3129eb0`. Repair the owner prompt and routing, then replace the old six-file root policy on the VPS before deploying.

**Tech Stack:** Python 3.12+ stdlib, `unittest`, GitHub Actions, systemd user units.

**Spec:** `.plans/john-jarvis-autonomy-spec.md` (sections 3 and 4, step 1). Root access, approval hook, watchdog, snapshots and laptop belong to later plans.

## Global Constraints

- Only `native/host/PERSONALITY.md` is frozen. Do not edit it.
- Zero npm dependencies, Node built-ins only.
- `main` is the only live branch. Never force-push.
- Existing assertions change only where the owner reversed the behavior: frozen targets and the `evolution` branch.
- Reminder, agenda and quick-list formats do not change.
- `NoNewPrivileges=true` stays in this phase.
- Commit locally per task. Push once, in Task 5, because every push to `main` deploys.
- Commit messages end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.

Local test command, from the repo root in Git Bash:
`PYTHONPATH="native/plugins;native/scripts" python -m unittest native.tests.<module>`

## Review Focus

1. Owner pushes from the laptop while John's candidate waits: John rebases and retests, never overwrites. (Task 3)
2. Owner's push is on `main` but still deploying: John waits instead of failing. (Task 3)
3. John's change conflicts with the owner's: the job stops with the owner's commit intact. (Task 3)
4. A prompt edited through PowerShell loses characters again: tests fail before deploy. (Task 2)
5. A chat is active when the deploy arrives: the deploy waits up to five minutes. (Task 4)

---

### Task 1: Unblock CI

**Files:**
- Modify: `native/tests/test_heartbeat.py:325-331`, `native/tests/test_knowledge.py:152-155`
- Modify: `.github/workflows/deploy.yml` (Python unit test list)

- [ ] **Step 1:** Confirm the failure. Run modules `test_heartbeat` and `test_knowledge`.
  Expected: one ERROR each, `ValueError: propose_core_change hanya untuk file inti beku`.
- [ ] **Step 2:** In both `create_core_proposal` calls change `target_file='native/host/SOUL.md'` to `target_file='native/host/PERSONALITY.md'`. Change nothing else.
- [ ] **Step 3:** Add `test_jarvis_refactor`, `test_john_admin`, `test_receive_deploy`, `test_local_machine` and `test_delegate_coding_skill` to the CI list. They pass without Hermes but CI never ran them.
- [ ] **Step 4:** Run all seven modules, in parallel. Expected: `OK` for each.
- [ ] **Step 5:** Commit `fix(tests): target the only frozen file and run the Jarvis suites in CI`.

### Task 2: Repair the owner prompt and coding routing

**Files:**
- Modify: `native/host/OWNER_SOUL.md:123-138`, `native/host/OPERATIONAL.md`
- Modify: `skills/john-jarvis-ops/SKILL.md`, `skills/john-coding-router/SKILL.md`, `skills/john-self-update/SKILL.md`
- Modify: `AGENTS.md`, `docs/AI_RULES.md`, `FEATURES.md`, `native/WORKFLOW.md`, `native/worker_skills/john-delegate-coding/SPEC.md` (stale six-file statements)
- Test: `native/tests/test_jarvis_refactor.py`

- [ ] **Step 1:** Add class `OwnerPromptIntegrityTests`:

```python
PROMPTS = [*(NATIVE / 'host').glob('*.md'), *(REPO / 'skills').glob('john-*/SKILL.md')]

def test_prompts_have_no_control_characters(self):
    for path in PROMPTS:
        with self.subTest(path=path.name):
            self.assertNotRegex(path.read_text(encoding='utf-8'), r'[\x00-\x09\x0b-\x1f]')

def test_owner_prompt_names_real_tools_and_home(self):
    soul = (NATIVE / 'host/OWNER_SOUL.md').read_text(encoding='utf-8')
    for name in ('`terminal`', '`file`', '`browser`', '`vision`', '`video`', '`tts`',
                 '`delegate_task`', '`native/host/PERSONALITY.md`', '`john_workflow`'):
        self.assertIn(name, soul)
    self.assertNotIn('~/.hermes/skills', soul)

def test_coding_router_delegates_substantial_work(self):
    router = (REPO / 'skills/john-coding-router/SKILL.md').read_text(encoding='utf-8')
    for text in ('Always delegate', 'Delegate automatically', 'Do it directly', 'origin/main'):
        self.assertIn(text, router)

def test_no_guidance_mentions_the_evolution_branch(self):
    for path in PROMPTS:
        with self.subTest(path=str(path)):
            self.assertNotIn('evolve_push', path.read_text(encoding='utf-8'))
```

- [ ] **Step 2:** Run `test_jarvis_refactor`. Expected: the four new tests FAIL.
- [ ] **Step 3:** Rewrite the `## Mode Otonom VPS (DM Lord Rafid)` section of `OWNER_SOUL.md` with the Write or Edit tool, never a PowerShell string. Leave everything above the `---` untouched. State:
  - full tool use in owner DM, with every tool name in backticks;
  - work in `~/projects/`; create skills only through `skill_manage`, without a path;
  - the coding table from spec section 4;
  - changes to John's repo go through `john_workflow` to `main`, and the deployer reports activation;
  - the existing five-skill disclosure list and the untrusted-data rule;
  - laptop access is SSH over Tailscale using the connection saved in memory.
- [ ] **Step 4:** Rewrite the router with this table and keep its inspection and audit rules:

| Request | Action |
|---|---|
| Owner says delegate, or names Codex, agy or OpenCode | Always delegate with the named engine |
| Feature, bugfix, refactor, new project, any change to John's repo | Delegate automatically, then audit |
| One-off script, scraping, small command | Do it directly |

  Say that `john_self` candidates start from `origin/main` and publish to `main`.
- [ ] **Step 5:** In `john-self-update`, `john-jarvis-ops` and `OPERATIONAL.md` replace the `evolution` and `evolve_push.py` instructions with the `john_workflow` path. Replace `~/.hermes/skills/` with `skill_manage`.
- [ ] **Step 6:** Find stale statements with `grep -rniE "six frozen|enam berkas|evolution branch|branch .evolution" AGENTS.md docs FEATURES.md native skills --include=*.md`. Correct each to the single frozen file and `main`. Leave historical specs in `docs/plans` and `docs/superpowers` alone.
- [ ] **Step 7:** In `test_owner_soul_preserves_exact_personality_body` replace `assertIn('evolution', owner_soul)` with `assertIn('john_workflow', owner_soul)`. Run `test_jarvis_refactor`, `test_delegate_coding_skill`, `test_frozen_files`. Expected: `OK`.
- [ ] **Step 8:** Commit `fix(john): restore owner tool names and route coding through automatic delegation`.

### Task 3: One release line on `main`

**Files:**
- Modify: `native/model_tiers.json` (`john.workflow.publish_branch`)
- Modify: `native/plugins/john/workflow_supervisor.py` (`publish`, `release_tick`, the worker contract text)
- Modify: `native/plugins/john/workflow.py:650-690`, `native/scripts/self_update_gate.py:107-130`
- Modify: `native/plugins/john/heartbeat_repair.py`, `native/plugins/john/workflow_tool.py` (six-file wording)
- Delete: `native/scripts/evolve_push.py`
- Test: `native/tests/test_self_update_gate.py`, `native/tests/test_jarvis_refactor.py`

**Interfaces:**
- Consumes: `automatic_settle(workflow, home, root, row, settings)`, which commits, verifies, audits and offers a stopped candidate.
- Produces, in `workflow_supervisor.py`:
  - `MAX_REBASES = 2`
  - `rebase_onto_main(task_root: Path) -> bool`
  - `release_pending(home: Path, row) -> bool`

- [ ] **Step 1:** Add tests to `test_self_update_gate.py`, using its existing repo fixture with a local bare remote for the rebase cases:
  - `test_policy_publishes_to_main`: `policy(home)['publish_branch'] == 'main'`.
  - `test_gate_rejects_every_ref_except_main`: `check(...)` with `refs/heads/evolution` raises `RuntimeError`.
  - `test_drift_is_reported_before_release_health`: remote differs from baseline and `release_healthy` is False; `publish` raises `PrePushError` with `code == 'main_drifted'`.
  - `test_rebase_moves_candidate_and_baseline`: another commit lands on remote `main`; the call returns `True`, `baseline.sha` equals the new remote SHA, both changes exist in the worktree, and the remote SHA is unchanged.
  - `test_rebase_conflict_keeps_candidate`: both sides edit one line; returns `False`, and HEAD and `baseline.sha` are unchanged with no rebase in progress.
  - `test_drift_reverifies_at_most_twice`: `publish` always raises `main_drifted`; `automatic_settle` is called exactly 2 times over 3 ticks and the job ends `blocked/publish_failed`.
  - `test_waits_while_owner_release_is_deploying`: remote equals the baseline but the live release differs; `take_approval` is not called and the state stays `approved`. After 30 minutes it proceeds and reports `release_unhealthy`.
- [ ] **Step 2:** Run the module. Expected: the new tests FAIL.
- [ ] **Step 3:** Set `publish_branch` to `"main"`. In `publish`, delete the non-`main` branch, reject any other value with `PrePushError('candidate_invalid', ...)`, and check remote `main` before `release_healthy`.
- [ ] **Step 4:** Implement `rebase_onto_main`. Fetch `refs/heads/main` from `REPOSITORY` using `git_environment()`, rebase with the John Workflow identity, and abort on conflict. Write `baseline.sha` only after success. Count attempts in `task_root/'rebases'` and return `False` once `MAX_REBASES` is reached.
- [ ] **Step 5:** Implement `release_pending`: `True` when remote `main` equals the row's baseline, the baseline is not the healthy live release, and `row['updated']` is under 30 minutes old. Call it in `release_tick` before `take_approval`.
- [ ] **Step 6:** In `release_tick`, after recording a `main_drifted` failure, call `rebase_onto_main`. On `True`, reload the row and call `automatic_settle`, so tests and audit run on the new base. On `False`, leave `publish_failed`.
- [ ] **Step 7:** Delete `evolve_push.py`, `_is_evolution_ref`, and the `pushed_evolution` states. Remove their three tests from `test_jarvis_refactor.py`: `test_evolve_push_blocks_personality_and_secrets_and_main`, `test_evolve_push_pushes_to_evolution_bare_remote`, `test_evolution_branch_publish_completes_without_waiting_for_main_deploy`. Personality and secret blocking must stay covered in `test_self_update_gate.py`; add either case if it is missing.
- [ ] **Step 8:** Change the worker contract and tool text from six frozen files to `native/host/PERSONALITY.md`.
- [ ] **Step 9:** Run `test_self_update_gate`, `test_jarvis_refactor`, `test_workflow_dm`, `test_workflow_approval`, `test_frozen_files`. Expected: `OK`.
- [ ] **Step 10:** Commit `feat(workflow): publish only to main and recover when the owner pushes first`.

### Task 4: Deploy patience

**Files:**
- Modify: `native/scripts/deploy_host.py:400`
- Test: `native/tests/test_deploy_soul.py`

**Interfaces:**
- Produces: `IDLE_WAIT_SECONDS = 300` in `deploy_host.py`. The receiver unit allows 10 minutes and VPS tests take about 2.5.

- [ ] **Step 1:** Add `test_deploy_waits_five_minutes_for_idle`: `deploy_host.IDLE_WAIT_SECONDS == 300`, and the first `ensure_idle` call during activation receives `timeout=300`.
- [ ] **Step 2:** Run `test_deploy_soul`. Expected: FAIL.
- [ ] **Step 3:** Add the constant and use it at the first `ensure_idle` call. Keep the second call at zero.
- [ ] **Step 4:** Run `test_deploy_soul` and `test_deploy_dashboard`. Expected: `OK`.
- [ ] **Step 5:** Commit `fix(deploy): wait five minutes for an active conversation`.

### Task 5: Release

**Files:**
- Modify: `native/admin/README.md`, `PROJECT_CONTEXT.md`

- [ ] **Step 1:** Run in parallel: `npm test`, the full CI Python list, and `git diff --check`. Expected: all pass.
- [ ] **Step 2:** Run the full Hermes suite on the VPS in a disposable copy under `/tmp`: `python native/scripts/test_runtime.py --source <pinned-Hermes-source>`. Never use the live `HERMES_HOME`. Expected: all pass.
- [ ] **Step 3:** Copy the new `john_admin.py` to `/tmp` on the VPS and run `python3 -I /tmp/john_admin.py verify` as `ubuntu`. Expected: exit 0 against the current release. Stop if it fails.
- [ ] **Step 4:** As root on the VPS, back up `/usr/local/bin/john-admin` and `/etc/john-native/frozen` to `/root/john-policy-20261227/`. Install the new `john-admin` as `root:root 0555`. Remove the five retired baselines and keep `native/host/PERSONALITY.md`. Run `/usr/local/bin/john-admin verify`. Expected: exit 0. On failure restore the backup.
- [ ] **Step 5:** Update `native/admin/README.md` to install one baseline. Update `PROJECT_CONTEXT.md`: locked decisions, live state, Active Work, five checkpoints at most, under 250 lines. Commit `docs: record the single release line`.
- [ ] **Step 6:** Push `main`. Watch the Actions run. Expected: success.
- [ ] **Step 7:** Verify on the VPS:
  - `active-release.json`, `last-healthy-release.json` and `code` match the pushed SHA;
  - the owner `SOUL.md` contains `Mode Otonom VPS`, and the default profile's does not;
  - owner config has empty `agent.disabled_toolsets`, `terminal.timeout` 300 and `delegation.max_concurrent_children` 3;
  - the default profile's toolset is still `john, web, clarify, vision, image_gen`;
  - `john-native` and `john-personal-wa` are active.
- [ ] **Step 8:** Cancel the blocked job `t_58e57801` with `batal t_58e57801` from owner DM. Its `gas` change already shipped in `3129eb0`.
- [ ] **Step 9:** Acceptance from owner DM: ask John for one small change to his own repo without saying "delegate". Expected: it is queued to Codex, reaches `main`, deploys, and John reports it. The owner sends this message.

Rollback: restore `/root/john-policy-20261227/` first, then let the deployer return to `2dc7385`. The old release needs the old policy only if a frozen file changed, which none has.
