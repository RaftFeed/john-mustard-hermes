# Owner technical workflow

## Operational source

`native/model_tiers.json` is the versioned source for model/fallback, worker bounds
and transport ownership. `scripts/operational_config.py` exposes managed settings
and reports drift without dumping aliases or secrets. Provisioning uses the same
source, with staging transport disabled. Existing profiles are not replaced:
production aliases, admission lists, credentials and sessions remain untouched.
Source default now matches independently read-back production Flash Medium.
Persona defers model facts to configuration rather than naming a stale default.

## Queue and recovery

`john_workflow` requires authenticated owner DM, including tool calls made when
its schema is visible in restricted profiles. Task creation deduplicates by
transport message ID. Status returns stages/evidence; steering appends to the
existing job. No caller-supplied recipient, database or workspace field exists.

Jobs use native Kanban tasks and a small extension in the same SQLite/WAL store,
under the owner profile's `runtime/john-workflow.db`. Native tasks stay blocked:
upstream dispatcher timeout/reclaim automatically retries, which conflicts with
owner's interrupted-wait requirement. John extension atomically claims only the
oldest unfinished job; interrupted/blocked head is a barrier. No second scheduler,
business writer or WhatsApp transport is introduced.

One native no-agent cron callback supervises separate `john-opencode-workflow-*`
systemd user units. Worker arguments are fixed argv, not a shell. Model IDs are
checked against installed OpenCode catalog before launch. Private task files,
isolated Git worktrees and steering survive release switches. Secretary business
tools use their existing independent database and reminder cron path.

Gateway startup stops any known workflow worker, snapshots effects and records
interrupted/wait-resume. A stopped/timed-out worker never automatically replays
mutations. Gateway/VPS restart always requires explicit owner resume after effect
reconciliation. Normal exits/watchdog stops use `workflow_verify.py`: independently
run npm/native tests, inspect clean local SHA and intended remote main SHA, and
check official deploy ledgers/code/service/bridge health for runtime changes.
Both ledgers must match, identify the exact release path, and record deployment
after this task's baseline capture. Main SHA is read again after test gates.
These deterministic receipts can complete John repository jobs automatically.
Generated worker `done` text never counts. An unchanged-baseline, unpublished job
whose captured tools are exclusively read-only may automatically continue once on
next catalog-validated model. Shell/write/external uncertainty stays blocked;
operator reconciliation remains available for cases automation cannot prove.

Stagnation observes changes to Git HEAD, tracked diff, status and untracked file
content, plus distinct completed structured read/test tool events captured directly
from OpenCode JSON stdout. Duplicate observations and generated progress prose do
not reset watchdog. Defaults (600-second useful-progress idle window,
1800-second unit runtime, two attempts)
are conservative configurable resource ceilings, **not measured response SLAs**.
Read-only analysis can advance without Git changes; hard runtime bounds novel churn.

Transition notices are keyed by task/attempt/state/stage and claimed before native
cron delivery. Unknown send outcome is never retried by John; claimed means
delivery unknown, not receipt. Reconnect coalesces pending milestones to latest
per job. Native cron retains its own execution/delivery evidence. No chat body is
included in a transition notice.

## Operator reconciliation

Run outside gateway, with existing Hermes dependency interpreter and
`JOHN_HERMES_SOURCE`, `HERMES_HOME` bound to installation. Prepare a private JSON
receipt with `uncertain_effects: false`, actual test outcomes/local and remote SHA,
deploy health and delivery status as relevant. Inspect unit/worktree/remote effects
first. Invoke:

```
python native/scripts/workflow_operator.py --home OWNER_PROFILE --id TASK_ID --evidence PRIVATE_JSON
```

This proves unit stopped and leaves job waiting for owner's explicit resume.
`--finish` reruns independent test/Git/deployment gates; supplied JSON cannot
authorize completion, even with `acceptance_verified: true` or `verification`.
It opens queue only after those gates pass. Active workers cannot be cancelled
or completed through this interface.

## Persistent test environment and GitHub

Keep test virtualenv outside releases and worktrees. Runtime Hermes environment
need not contain legacy runner's Flask/PyMuPDF/Pillow/python-docx dependencies.
Inspect installed environments first; if absent, create a separate virtualenv
using existing Python and install only missing test dependencies. Never alter
Hermes managed dependency generation to satisfy legacy runner tests. Use Node22
and test virtualenv on PATH for `npm test`; use existing runtime interpreter,
bootstrap and pinned `HERMES_SOURCE` for native unittest suite.

Git credentials remain operator-managed, outside releases. Default SSH identity
targets wrong repo. Explicit existing `john-native-github` identity successfully
read intended main and passed dry-run push; worker/verifier select it via argv/env,
without changing SSH config or copying secrets. An
isolated clone from a verified Git bundle can continue implementation. Export
verified commits to private task directory for root's credentialed push. Official
`deploy_host.py` remains required after pushed main independently verified, in a
separate systemd user unit with health/rollback. No deployment gate is bypassed.

## Acceptance ledger

Automated tests use isolated business data/native Kanban and transport fixtures;
they do not prove live WhatsApp delivery or real worker model success. Before
claiming full six-part acceptance, after push/deploy:

1. Owner triggers two bounded technical jobs in DM; hold first worker. Ask normal
   task/agenda read and reversible scoped change; verify reminder callback remains
   available. Verify second job queued and no second worker.
2. Steer first ID; verify one worker uses steering at safe boundary.
3. Stop/restart at known commit/push/deploy boundaries. Verify effects/SHAs, wait
   state and head barrier, then explicitly resume once.
4. Exercise non-owner DM rejection and existing group mention/reply/quote admission
   without extending rights. No group broadcast or business mutation for testing.
5. Verify transition dedup and actual owner receipt separately from connected health.

Live incoming acceptance and production activation remain pending until recorded
with actual evidence. Do not count fixture success as full WhatsApp verification.
