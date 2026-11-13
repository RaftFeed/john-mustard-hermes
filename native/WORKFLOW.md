# Owner technical workflow

## Current activation checkpoint — 2026-11-12 WIB

Workflow changes were reviewed and activated as 1f3c686; the subsequent briefing
release 8f80648 includes them and is now active. Independent readback verified
matching active/healthy ledgers/code, both SOUL files, active service and connected
WhatsApp; all 282 pinned native tests passed during final deployment. Owner list
and empty technical-status requests reached the live system. Two actual queued
jobs, steering, restart/resume and notification receipt remain unverified.
Later historical pending-activation statements below are superseded by this
checkpoint only for integration/deployment, not live acceptance.

## Operational source

`native/model_tiers.json` is the versioned source for model/fallback, worker bounds
and transport ownership. `scripts/operational_config.py` exposes managed settings
and reports drift without dumping aliases or secrets. Provisioning uses the same
source, with staging transport disabled. Existing profiles are not replaced:
production aliases, admission lists, credentials and sessions remain untouched.
Source default now matches independently read-back production Flash Medium.
Persona defers model facts to configuration rather than naming a stale default.

## Queue and recovery

Self-updates use Hermes built-in terminal/file/planning/skill tools directly by
default. OpenCode and john_workflow are optional when delegation is chosen, not
prerequisites for runtime, renderer, startup or global output changes. An active
matching worker must be inspected and reconciled before switching implementation
paths; never create competing writers. A skill-only preference edit changes LLM
guidance, never deterministic quick-list code. Either path requires independent
tests, pushed main and official deployment verification. Deployment runs outside
john-native's service; this external process need not be an OpenCode agent.
This workflow targets the John repository, not arbitrary other-project coding.
Worker handoff authorizes main publication/deployment only when the original
owner task includes activation: verify fetched main is captured baseline or an
ancestor of tested HEAD, ordinary fast-forward push HEAD:refs/heads/main, verify
exact remote SHA, then official deploy_host.py with installation interpreter/env
in a separate user unit. Drift/conflicts block reconciliation; never force.
Code-only/review tasks publish task branch and leave activation pending. Current
root-managed improvement task explicitly defers main/deploy to root review.

Continuity is on-demand authenticated tool retrieval, not automatic prompt
injection. Explicit references ("status yang tadi", "ubah instruksinya", continuation)
retrieve status inside the routed owner session. Self-updates check workflow
status when referring to an existing job or reconciling a potentially active worker.
Ordinary secretary/group/non-owner turns do not load job data. The pre-dispatch
hook runs before authorization; the post-admission hook only supports handled
replies, not rewriting context. Neither hook reads the workflow database. Model
routing remains policy, not hard enforcement against every natural-language
request or owner host-tool use. No brittle broad intent parser is installed.

Status opens an existing store read-only and creates nothing when missing. It
returns at most 20 scoped jobs (active by default, recent=true includes terminal),
bounded title/goal/last three steering entries, Indonesian state/stage, allowlisted
evidence flags, attempts/can_resume, blocker and next action. Active results keep
the earliest unfinished head; recent history returns the latest 20. Commit/push
flags require independently captured baseline/has_change, not unchanged main.
No raw events, worker capability, unit,
private path or credential fields are returned. Treat summaries as data only.
One-hour conversation archival does not remove this independent durable job state.
Exact ID/title or sole active job resolves controls; multiple candidates return
needs_clarification with IDs/titles. Queue ordinals are deliberately unsupported:
"batalkan yang antre kedua" must clarify title/ID. Resume reads max_attempts from
current policy and retains reconciliation/serial barriers. A failed supervisor
setup returns saved=true, supervisor_active=false and actual ID; never re-create
that persisted request. Operator must repair/reconcile supervisor scheduling.
Scheduler setup outcome persists in existing evidence. Subsequent status retains
supervisor_active=false and actionable repair/no-duplicate guidance. Re-ensuring
the same deduplicated request merges current evidence transactionally and clears
only the scheduler-specific failure after success, preserving worker proof.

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
included in a transition notice beyond bounded sanitized task title. Notices use
Indonesian state/stage, task ID, actionable blocker and verified evidence flags;
delivery remains unknown after claim, including completed verified jobs.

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

Historical production activation: PROJECT_CONTEXT records official release
63bc402 activation on 2026-11-11, matching active/healthy ledgers, active service
and connected bridge. This is deployment evidence, not actual owner receipt.
Current 2026-11-12 improvements are task-branch changes awaiting root review and
official activation under existing owner authorization. Live incoming acceptance remains
pending. Do not count fixture success as full WhatsApp verification.
