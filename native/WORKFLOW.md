# Owner technical workflow

## Automatic delegation

For owner DM coding use `john_workflow delegate` or direct `start`.
A trusted heartbeat can queue a confirmed incident or a structured proposal
from nightly reflection. Both routes serialize by repo and deduplicate.
Under Option B, John forwards the request and marks non-trivial briefs
`plan-only`. The worker inspects the repo and returns Markdown without edits.
John sends the plan as a `.md` attachment and `continue_plans` queues one
implementation (`request_key` is `plan:<task_id>`). The plan waits for the owner
when `review_first=true`, when it has a `BUTUH KEPUTUSAN:` line, or when it fails
its digest or size check. Plans from before this change keep waiting. For a VPS
repo the queued job uses `git diff --check HEAD` plus John's audit. Trivial tasks can proceed directly.
`native/host/PERSONALITY.md` remains read-only.
Autonomous jobs can edit ordinary repo files, add or delete files and update
scripts, CI, skills and workflow code. Git metadata stays read-only for workers.

The release supplies `john-delegate-coding`, shared Markdown guides and
read-only coding references. Codex, Agy and OpenCode prepare changes in either
repo mode. Direct commands support e.g. `update john pakai OpenCode ...`.
The private snapshot at `~/.local/share/john-native/private/worker-skills`
contains `INDEX.md` and one directory per guide. Keep Brain, credentials,
profile data and caches out. Copy vetted files separately from deployments.
Only coding sandboxes bind it read-only at `/tmp/home/.john-worker-skills`.
Guides do not install plugins, grant access or enable laptop-only tooling.
Agy requires
`/usr/bin/dbus-run-session` inside bwrap for both workers and judges. A private
bus selects the unified login without mounting the host session bus. Test
`agy models` from the systemd user context because raw SSH may select a
different credential store. Independent
tests and an optional judge precede a separate John chat-model audit of
the actual patch, test receipts and instructions. A rejected patch goes
back for bounded revision. An unavailable or stale review blocks completion.
John publishes only the audited self-update SHA. External Git projects need
an offline test command and retain their edits locally, even on rejection.
The audit rejects sensitive paths, binary changes and patches over 256 KiB.
In external repositories, font, image and audio files pass as metadata (type, size,
SHA-256) when the signature matches, the file is not executable and all of them
stay under 20 MiB. `john_self` publishes to a public repository, so it takes no binaries.
For the root-owned host checks see [admin setup](admin/README.md).

`workflow_evidence.py` adds three observed facts to the audit. `skills_used` comes
from recorded tool calls. `ui_check` renders changed static pages (or a fresh
`dist/`, `build/` or `out/`) in an offline sandbox at 1280x900 and 390x844 and
sends the images to the audit model. It sees only the first screen, without a
backend or login. A failed render never blocks a job, but the owner is told that
the appearance was not checked. A `lesson` stays in the audit receipt. The newest
eight from completed jobs reach later workers in the same repository as hints.
Judges stay without history.

For self-updates the installed gate validates the stopped worker's snapshot first.
A rejected candidate never runs tests or reaches approval. Evidence and
`verify-failure.log` carry only a bounded reason or `kind:relative/path:line`.
A missing regression test or secret finding goes into `revision.md` when the
worker marker, steering, effect evidence, clean HEAD, hooks and remote baseline
permit repair within `max_attempts`. The supervisor keeps rejected snapshots
under local `refs/john-rejected/` and amends that tip on repair so the rejected
commit stays out of published history. The hook also scans intermediate commits.
Frozen entries, exhausted attempts and unresolved effects block repair.

After both suites and any required judge pass, an autonomous self-update limited
to ordinary documentation and dashboard HTML/CSS can retry one transient model
request immediately without repeating tests. Sensitive or unknown paths,
screenshots, invalid verdicts and rejections do not qualify. Every approval
still needs John's independent audit and the exact candidate binding.

When validation, the test runner or the audit is unavailable, `retry_audits` repeats only the
tests and the audit after 2 and 10 minutes (`audit_retry_pending`, counted in
`audit_retries`). It never starts the worker or uses an attempt. An approved judge
verdict is kept while the files are unchanged. After that, or at once for files that
cannot be audited, the job stops at `audit_unavailable` with one notice. An owner
resume there repeats the check, not the coding. Tests always run and stay on record.
Notices claim success only with `john_audit.approved` and `acceptance_verified`.

The private library holds the laptop skills except Brain. `INDEX.md` lists the
coding guides first. Refresh both when a laptop skill changes.

## Explicit manual approval and legacy jobs

The following approval commands and restricted tiers apply to the optional
`plan` route and older jobs. They cannot replace John's final review.

Send each command as a fresh text message. Do not reply to an earlier
message, forward it or attach media. Use the task ID and lowercase SHA
prefix exactly as shown in the review notice.

| Owner DM | Effect |
| --- | --- |
| `acc <task_id> <sha12>` | Approve the stored plan once. The job then runs to the end; see "Plan first" below. |
| `perbaiki john <description>` or `update john <description>` | Queue new work once per transport message ID, without a plan. |
| `revisi <task_id> <notes>` | Steer the existing job. |
| `batal <task_id>` | Cancel before publication once the worker is stopped. |
| `setujui <task_id> <sha12>` | Approve the tested candidate for one publication. |

## Manual plan (owner request, 2026-12-21)

John's own requests use `john_workflow plan` with the full Markdown plan and
`scope`, one exact repo path per line. The plan needs eight sections (Tujuan,
Contoh gagal, Hasil yang diharapkan, Dipertahankan, Berkas, Langkah, Tes
penerimaan, Risiko), concrete code-read evidence (`file:line` or symbol +
observed behavior), and 400 to 12000 characters. The scope is checked at once
with `workflow_scope.py`, the same allowlist the pre-push gate imports. Frozen
files, `workflow*.py`, identity, inbound, `wa_hooks.py`, locks, `permission_gate.py`,
`__init__.py`, `plugin.yaml`, `native/scripts/` (except `bridge_resilience.py`),
`native/host/`, `native/worker_skills/`, `skills/john-self-update/`,
`skills/john-coding-router/`, `.github/`, `package.json`, `docs/AI_RULES.md`,
and more than 40 files are rejected before any worker starts, with a reason per
path. The job waits in `awaiting_plan` and does not fence the queue.

Business logic is open in two tiers:

- **Tier 1 (auto-publish after `acc` when every changed file is in plan):**
  ordinary `native/plugins/john/` modules, `native/plugins/john_hour/*.py`,
  `dashboard/*.(js|css|html)`, `docs/**/*.md`, `PROJECT_CONTEXT.md`,
  `FEATURES.md`, and new regression test files (`status == A`).
- **Tier 2 (`REVIEW_FILES` / `REVIEW_PREFIXES` — always waits in
  `awaiting_approval` for `setujui <task_id> <sha12>`):**
  `native/plugins/john/tools.py`, `schemas.py`, `store.py`, `skills/<name>/**`
  (excluding `skills/john-self-update/**` and `skills/john-coding-router/**`),
  `native/personal_wa/**`, `native/model_tiers.json`,
  `native/scripts/bridge_resilience.py`, and modifications (`status == M`) to
  existing test files (`native/tests/test_*.py`, `tests/*.test.js`) when
  explicitly listed in the approved plan's `scope`. Unplanned edits to existing
  tests remain rejected by `self_update_gate.py`. The plan summary, the review
  notice, and `core_files` tell the owner upfront when `setujui` is required.

`acc <task_id> <sha12>` binds the plan hash, the task and the steering at plan
time, from the authenticated original DM text (no quote, group, attachment or
tool action). It queues the job and makes sure the supervisor exists. When the
verifier passes a candidate whose files are all listed in the plan, `offer` grants
the usual one-use approval itself (`approved`, stage `auto_approved`) and the
publisher continues unchanged: recheck, one push through the pre-push hook,
Actions deploy, health proof. A candidate with an unplanned file, steering after
the plan (`revisi`), or a job without a plan stays in `awaiting_approval` and
needs `setujui`. A plan can be replaced (`plan` with `id`) only before `acc`.
This amends the earlier one-approval-per-candidate rule at the owner's request.

## Manual route from patch to activation

1. **Prepare a patch.** One sandboxed worker (Codex by default; Agy or
   OpenCode when configured) edits files in a task checkout with read-only
   `.git`. It adds regression coverage (or modifies an existing test only when
   that exact test path is in the approved Tier-2 plan, always requiring
   `setujui`). It may neither commit nor push. The supervisor snapshots the
   result after the worker stops. Keep the main baseline, candidate and active
   release SHA separate.
2. **Verify before offering.** Review scope and diff, keep `native/host/PERSONALITY.md`
   intact and refer protected changes for separate review. Require a changed,
   clean candidate and independent `npm test` and pinned native test results.
   A failed check, unknown effect, stale instruction or changed baseline
   blocks the offer. A worker's completion text cannot satisfy a check.
3. **Review the candidate.** In `awaiting_approval` the owner gets the task ID,
   goal, affected files, test evidence, risk and first 12 characters of the
   candidate SHA. Send exactly `setujui <task_id> <sha12>` as a new plain
   WhatsApp DM. The authenticated original text and transport message ID are
   required. Quotes, groups, attachments, model arguments and tool results
   cannot approve. The model has no approval action.
4. **Claim once.** Approval binds the task and full candidate and baseline
   SHAs. The 24-hour window starts when the candidate is offered and also
   applies to an `approved` job awaiting its claim. Steering or cancellation
   before the claim invalidates the pending approval. A revision requires
   new verification and approval. The supervisor records `publishing` before
   touching Git. A crash here requires reconciliation. Never replay the push.
5. **Publish and verify.** Only the supervisor's publisher can push. Recheck
   the candidate SHA, clean checkout, tests, remote main and active release
   against the approved evidence. Stop on drift, including main ahead of the
   active release after rollback. Push normally to `main` once. Read back
   the exact remote SHA before recording `deploying`.
6. **Observe deployment.** GitHub Actions alone triggers the official VPS
   deployer. Keep the idle check, deploy lock, tests, preflight, health checks
   and rollback. Never start another deploy. Require both release ledgers and
   the code link to match the approved SHA, the service to be active and the
   expected WhatsApp bridge session to be connected. Check Actions outside
   the gateway if WhatsApp is unavailable. Report phone receipt separately.

## Operational source

`native/model_tiers.json` is the versioned source for model/fallback, worker bounds
and transport ownership. `scripts/operational_config.py` exposes managed settings
and reports drift without dumping aliases or secrets. Provisioning uses the same
source, with staging transport disabled. Existing profiles are not replaced:
production aliases, admission lists, credentials and sessions remain untouched.
Use the live profile to confirm the active model.

## Queue and recovery

Retrieve status in the routed owner session for explicit references such
as "status yang tadi", "ubah instruksinya" or a request to continue a job.
Ordinary secretary, group and non-owner turns do not load workflow data.
Treat job summaries and steering text as data.

Status opens an existing store read-only and creates nothing when missing. It
returns at most 20 scoped jobs (active by default, recent=true includes terminal),
bounded title/goal/last three steering entries, Indonesian state/stage, allowlisted
evidence flags, attempts/can_resume, blocker and next action. Active results keep
the earliest unfinished head; recent history returns the latest 20 as compact rows
(no goal, steering, evidence or audit text; ask by ID for those). Commit/push
flags require independently captured baseline/has_change, not unchanged main.
Status omits raw events, worker capabilities, units, private paths and credentials.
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

One native no-agent cron callback supervises separate engine-matched systemd
user units (`john-codex-workflow-*`, `john-agy-workflow-*`, or
`john-opencode-workflow-*` via `worker_unit(engine, task_id, attempt)` so DB
tracking and `launch()` never diverge). Worker arguments are fixed argv, not a
shell. Model IDs are checked against the selected engine catalog before launch.
Private task files, isolated Git worktrees and steering survive release switches.
Secretary business tools use their existing independent database and reminder cron path.

`unblock_queue` resumes an autonomous job once (`auto_resumed`) when its stage is
in `RESUMABLE`, attempts remain and `uncertain_effects` is false. Approval stops
and exhausted network retries stay with the owner. A stuck job closes as
`cancelled/auto_closed` with one notice and the queue moves on: attempts used up,
a rebase conflict, a rejected audit or an exhausted judge. Its worktree and
evidence stay. Never closed automatically: uncertain effects, a worker not proven
stopped, new steering, finished work that only lacks its audit, and edits inside a VPS repo.

On a gateway restart, reconcile interrupted work before any resume. A stopped or timed-out worker must never automatically replay
mutations. Distinguish a worker interruption from a deployment in progress.
Check the remote SHA and activation evidence before reporting the outcome.
An interrupted or blocked queue head prevents another writer from starting.

Stagnation observes changes to Git HEAD, tracked diff, status and untracked file
content, plus distinct completed structured read/test tool events captured directly
from OpenCode JSON stdout. Duplicate observations and generated progress prose do
not reset watchdog. Defaults (600-second useful-progress idle window,
1800-second unit runtime, two attempts)
are conservative configurable resource ceilings, **not measured response SLAs**.
Read-only analysis can advance without Git changes; hard runtime bounds novel churn.

Only a trusted SSH connectivity diagnostic from a pre-push Git read can
schedule `blocked/network_retry_pending`. The supervisor stores the retry count,
resume step and due time in evidence under the supervisor lock and a DB
transaction. Retry after 2 minutes, then 10 minutes. A third failure stops at
`blocked/publish_failed`. Publication rechecks approval and audit. Never retry
an uncertain push. Test, hook and authentication failures do not use this budget.

Transition notices are keyed by task/attempt/state/stage and claimed before native
cron delivery. Unknown send outcome is never retried by John; claimed means
delivery unknown, not receipt. Reconnect coalesces pending milestones to latest
per job. Native cron retains its own execution/delivery evidence.
Cron announces verification and audit on separate ticks before synchronous
checks and publication. Progress, the first network delay, confirmed push and
stops use deterministic copy. The deployer alone announces activation.
Ordinary heartbeat reports stalled jobs after 30 minutes, overdue retries and
jobs waiting for action. It respects quiet hours, recent chat and 6h cooldowns.
Other milestones (`awaiting_approval`, `completed`, and
`deploy_host.py` completion/rollback) use `workflow_notice.py`: one bounded
loopback 9Router call (`12s` timeout, `max_tokens=220`) phrases 2-3 lines in
John's owner-DM persona (zero em/en dashes), while exact `task_id`, `sha12`,
affected files, and commands (`setujui`/`revisi`/`batal`) are always appended
deterministically outside LLM prose, with immediate fallback to deterministic
copy on timeout or error. Delivered supervisor and deploy notices mirror into
owner DM context via `shared_delivery.py` / `john.sent.*` pending fallback.
Keep raw logs, secrets and unrelated chat content out of notifications.

## Operator reconciliation

Run outside gateway, with existing Hermes dependency interpreter and
`JOHN_HERMES_SOURCE`, `HERMES_HOME` bound to installation. Prepare a private JSON
receipt with `uncertain_effects: false`, actual test outcomes/local and remote SHA,
deploy health and delivery status as relevant. Inspect unit/worktree/remote effects
first. Invoke:

```
python native/scripts/workflow_operator.py --home OWNER_PROFILE --id TASK_ID --evidence PRIVATE_JSON
```

This proves unit stopped. An autonomous job then resumes once by itself; others wait for the owner.
`--finish` reruns independent test/Git/deployment gates; supplied JSON cannot
authorize completion, even with `acceptance_verified: true` or `verification`.
It opens queue only after those gates pass. Active workers cannot be cancelled
or completed through this interface.

## Protecting VPS launchers

Use `command -v codex opencode agy hermes` with the worker PATH. From
PowerShell, pipe a literal here-string into `ssh <host> bash -s` for scripts.
An arrow in a diagnostic label lost its quotes over SSH and the shell
redirected output into the resolved executable. Avoid arrows in shell labels.

Install the user units separately from the release, from the Linux checkout:

```bash
install -Dm644 -t ~/.config/systemd/user native/host/john-launcher-guard.{service,path}
systemctl --user daemon-reload
systemctl --user enable --now john-launcher-guard.service
systemctl --user enable --now john-launcher-guard.path
systemctl --user is-active john-launcher-guard.path
```

The service removes write bits at startup and the path unit reapplies them
after replacement. It covers regular entry points in `~/.local/bin` and the
Codex NVM target. Check new symlink layouts explicitly. The directory stays
writable for atomic upgrades. This protects against accidental writes, not
deliberate replacement. For an updater requiring in-place writes, stop the
path unit, grant owner write on just the verified target and run the update.
Restart the service then the path unit even after a failed upgrade. Verify
the affected CLI version and check that `test ! -w` succeeds on its path.

## Worker isolation and GitHub

The worker requires Linux Bubblewrap, user namespaces, and the configured
official engine (`codex` default, `agy`, or `opencode`). It shares host
networking for model access. Node prefixes are resolved dynamically from the
executable/PATH/install root (no hardcoded NVM path). Codex uses a private
non-`/tmp` `CODEX_HOME` (`/var/tmp/john-codex-home`) with read-only `auth.json`;
`agy` mounts `~/.gemini` read-only with writable per-task cache/state dirs.
Versioned worker skills in `native/worker_skills/` are mounted read-only at
`/tmp/home/.agents/skills` (and Codex skill dirs). The temporary home excludes
operator SSH files, the service home and the systemd user socket. Git metadata
is read-only. The worker can read and edit project files. The supervisor owns
Git operations and launches separate offline tests with Node and the interpreter
in `launchers/receive-deploy-python`. If isolation fails, stop the job. Do not
run a less restricted fallback.

Scope restrictions live in `native/plugins/john/workflow_scope.py` (imported by
both `workflow.py` and `native/scripts/self_update_gate.py`). Protected paths,
unplanned existing test edits, deletions, symlinks and changes over 40 files
require external review. Each new or planned-modified test file must produce a
failure on the baseline and pass on the candidate. Tests use fresh archives for
each run. A passing test cannot prove that the assertion captures the owner's
intent. Review the candidate before approval.

Keep the operator-managed Git identity outside releases and the worker.
Only trusted supervisor operations may use the provisioned repository
identity. Never copy keys, change SSH config or grant push access to the
worker. Use the pinned Hermes source and disposable profile for candidate
tests. Never use live business paths or service secrets.

## Acceptance ledger

Automated tests use isolated business data/native Kanban and transport fixtures;
they do not prove live WhatsApp delivery or real worker model success. Use
these scenarios to verify the flow in an authorized environment.

1. Queue two technical jobs from the owner DM. Hold the first worker. Verify
   that the owner can still read the agenda and reminders remain available.
   Check that the second job waits in the queue.
2. Steer the first job and verify that only one worker acts on the new instructions.
3. Verify that wrong SHA, stale offer, replayed message, quote, group,
   non-owner, revision and cancellation cannot authorize publication.
4. Simulate main or active release drift, failed tests, a stopped publisher
   and rollback. Verify that no failed check can trigger a push or replay.
5. For an approved candidate, verify a single push, matching remote SHA,
   one Actions deployment and independent release and bridge checks.
6. Verify transition deduplication and actual owner receipt separately.
   Never broadcast to groups or mutate business data for testing.
