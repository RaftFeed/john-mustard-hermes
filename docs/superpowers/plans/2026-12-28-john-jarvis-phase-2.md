# John Jarvis Phase 2 Implementation Plan

**Goal:** Give John `sudo` in the owner DM, after recovery and the four owner permissions work.

**Spec:** `.plans/john-jarvis-autonomy-spec.md` (sections 1, 2, 5 and 8, step 2).

**Order:** Tasks 1 to 4 ship in one deploy with `NoNewPrivileges=true` still set. Task 5 removes it in a second commit, only after the live proofs of tasks 1 to 4.

## Findings that shape the design

- `approvals.mode: off` also bypasses a plugin's `approve` directive (`tools/approval.py`, `_run_approval_gate`). Smart mode would bring back prompts for routine work. John therefore wraps `request_tool_approval` for his own rules only and waits on the same Hermes prompt.
- Hermes ignores exceptions from hooks. The hook catches its own errors and blocks host tools.
- Many calls arrive as `tool_call` wrappers. The hook reads the wrapped calls.
- All live cron jobs are `no_agent`. Reminders and briefings never pass through the hook.
- The unit restarts every 10 seconds with a start limit of 5 per 10 seconds, so it never reaches `failed` and `OnFailure` would never fire.
- The GitHub repository is public. Skills John wrote may hold private data, so automatic skill sync waits for the owner's choice of destination. Until then they are part of the snapshot.

## Constraints

- Only `native/host/PERSONALITY.md` is frozen. No npm dependencies. No force-push.
- Existing assertions stay, except the one that pins `NoNewPrivileges` on `john-native`, if any.
- Snapshots stay on the VPS with mode 0700 and never enter Git.

## Review Focus

1. The owner answers `ya` or `batal` instead of `/approve`. (Task 1)
2. A subagent or cron job reaches a gated action. (Task 1)
3. A harmless command mentions a risky word, such as `grep ufw`. (Task 1)
4. The watchdog fires while a deploy is already rolling back. (Task 3)
5. The healthy release itself fails, for example during an outage. (Task 3)

### Task 1: Permission gate and profile boundary

**Files:** create `native/plugins/john/permission_gate.py`, `native/tests/test_permission_gate.py`, `native/tests/test_permission_gate_runtime.py`; modify `native/plugins/john/__init__.py`, `native/scripts/owner_approvals.py`.

- `classify(tool, args, owner_ids) -> list[Finding]`, with `Finding(kind, detail)`. Kinds: `uang`, `pesan`, `hapus`, `akses`, `beku`.
- `guard(tool_name, args, **ids)` is the `pre_tool_call` hook. It blocks host tools outside the owner DM, blocks `beku`, and asks for the other four.
- `install_human_gate()` wraps `request_tool_approval` for `john_gate:` rules. One approval covers one call. No owner present, timeout or error means blocked.
- `approvals.deny` blocks force-push.

### Task 2: Snapshot before every deploy

**Files:** create `native/scripts/snapshot.py`, `native/tests/test_snapshot.py`; modify `native/scripts/backup.py` (optional `documents`), `native/scripts/deploy_host.py`.

- `take_snapshot(root, label, keep=7)` copies the business database, vault, knowledge, state databases, cron jobs and John's own skills, then verifies it.
- `drill(snapshot)` restores into a temporary directory and compares row counts.
- A failed snapshot stops the deploy before anything changes.

### Task 3: Watchdog

**Files:** modify `native/scripts/boot_watchdog.py`, `native/scripts/release_guard.py`, `native/scripts/deploy_host.py`, `native/host/john-native.service`, `native/host/john-watchdog.service`, `native/admin/README.md`; test in `native/tests/test_jarvis_refactor.py`.

- `StartLimitIntervalSec=300`, `StartLimitBurst=5`, `OnFailure=john-watchdog.service`. The deployer runs `reset-failed` before each start.
- A root-owned copy lives in `/usr/local/lib/john-native/`.
- The watchdog leaves a running deploy alone. It rolls back once. If the healthy release fails too, it stops rolling back and retries that release every 15 minutes, so an outage does not leave John dead.
- Drill on the VPS with a scratch root and a scratch unit. Production is not touched.

### Task 4: Deploy and prove

- Full suite on the VPS, npm test, secret guard, push, deploy, then install the root copy.
- Snapshot restored to a temporary directory. Gate exercised in the installed runtime.

### Task 5: Open `sudo`

- Remove `NoNewPrivileges=true` from `john-native.service` only. Prove `sudo -n true` inside the service and that the default profile has no host tools.
