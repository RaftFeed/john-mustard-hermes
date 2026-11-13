# Native runtime worker

Use when OpenCode delegation is chosen for owner-authorized John changes.
Self-updates may use Hermes built-in tools directly; OpenCode is optional.
Official deployment checks apply to either implementation path. This procedure
takes priority over historical hybrid instructions when using an OpenCode worker.

## Handoff

John records the requested result, allowed files, verified main/base SHA, current
health, prior effects and acceptance checks in a private task file outside Git.
Do not include secrets, unrelated history or user data. A worker receives no new
authorization: code-only requests do not authorize production deployment.

Resolve `.local/bin/opencode` from the operator home and verify its version and
`run --help`; the verified host version is 1.19.3. `.opencode/bin/opencode` is a
different 2.x executable with incompatible CLI flags. Select an available model
from the configured 9Router catalog, then verify connectivity with a no-tools
marker when readiness is unknown. Do not add `--auto` or change approval rules.

Start the worker through `systemd-run --user`, with a unique unit name beginning
`john-opencode-`, `--collect` and an appropriate `RuntimeMaxSec`. The command is
the absolute verified OpenCode executable followed by `run --pure --dir REPO
--model MODEL --format json --file TASK_FILE` and a static instruction to follow
the attached task. Quote every argument from validated paths; never concatenate
WhatsApp text into shell commands. Keep logs in the user journal and record the
unit name before launch. A foreground client may use `--wait --pipe`, but the
unit itself must remain outside john-native.service's cgroup.

For code edits use an isolated worktree from verified main, preserving existing
dirty work. Never edit the active release or shared upstream tree directly.
One writer per task; no recursive delegation. Follow repo instructions, inspect
the diff and run npm test plus affected native tests. Test failure stops the
task. Do not add npm dependencies, alter credentials or weaken existing tests.

## Activation, only when already authorized

Integrate the tested result to main before production activation. Use the
dependency-environment Python to run `native/scripts/deploy_host.py` with an
explicit full commit SHA, repository and installation root. The deployer must
also execute outside john-native.service. Do not replace its test/import gates,
lock, sustained health checks, startup guard, fallback ledger or rollback with
ad-hoc copying, symlink edits or a delayed restart.

Use the existing operator Git credentials; never print or copy keys. A failed
push, merge conflict or blocked permission stops deployment. A missing/failed
OpenCode worker does not prevent native Hermes implementation: inspect the
existing unit/session, stop/reconcile it and its effects before switching paths;
never launch competing writers or replay uncertain mutations.

## Completion proof

Persist the worker session/unit, changed files, test results, commit/push status
and final deploy output in the task result. John independently reads those
results, the active code symlink, last-healthy-release.json, service restart
count and WhatsApp health. Report requested/implemented/tested/deployed states
separately. A launched worker or exited restart command is not completion.
Real WhatsApp receipt requires an authorized message test; health alone does not
prove it. Failed workers do not disable the deterministic release safeguards.
