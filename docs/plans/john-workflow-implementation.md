# John workflow implementation

Authorized 2026-11-11. Baseline `8780fb1fa8f8d177c31d831dfa22742c102a40b5`, isolated private clone. No recursive delegation, npm dependencies, credential changes or business-data migration.

## Native map and extension boundary

- Pinned Hermes `4e724cc`: `cron/jobs.py` owns schedules, `cron/executions.py` owns execution receipts and dead-owner detection, `cron/scheduler.py` owns external workers and delivery. Reuse cron; no new timer or transport.
- `hermes_cli/kanban_db.py` owns durable tasks/comments/events; dispatcher auto-requeues timed-out workers. Default dispatcher recovery therefore does **not** satisfy mandatory interrupted-wait semantics. Keep workflow tasks blocked from its dispatcher; use a small deterministic supervisor driven by native cron.
- `gateway/run_watchers.py`, `run_notifications_*`, `kanban_watchers_notifier.py` provide profile-scoped delivery. John notifications must preserve verified owner-DM origin, use durable transition keys and refuse uncertain resend.
- John `identity.resolve_caller` is authoritative owner-DM capability; `tools.execute` and post-admission consumers preserve business scope. `jobs.TaskCron`/`agenda.AgendaCron` remain sole business reminder writers.
- `host_runtime.py` loads pinned source; `deploy_host.py` performs external-unit health/rollback. Production activation requires independently verified GitHub main.

## Increments

1. Reconcile operational source and persona: retain verified Flash Medium, aliases, single default transport. Add configuration drift checks and durable external test-environment guidance.
2. Add owner-only durable technical queue using native storage, serial claim, explicit interrupted resume, stage/effect evidence, steering and bounded stagnation. Keep mutations fenced until effects reconciled.
3. Integrate one external engineering worker and native cron supervision/notifications; secretary stays independent. Test concurrency, crash/restart and origin/dedup/admission boundaries.
4. Run full npm and pinned native suites, inspect callers/security, update context and commit each verified increment. Export cumulative Git bundle privately for root transport/push.
5. After root confirms pushed main, deploy with official deployer in separate user unit; record exact SHA and health. Real incoming owner-DM/group acceptance remains separate from fixtures and connected health.

## Acceptance and delivery gates

Tests must cover serial queue, interrupted head blocking queue, explicit resume/cancel, uncertain effect no replay, steering without second writer, bounded alternative/model switch, transition dedup, responsive secretary and unchanged transport admission. Store private state outside releases; never publish chat bodies or credentials.

Known baseline blockers: VPS GitHub key targets wrong repository (do not repair automatically); runtime Python has Hermes dependencies but lacks Flask required by full npm suite. Inspect existing environments before any installation. No deploy until push verified. No outbound acceptance messages unless safely necessary to verified owner DM; prefer incoming user-triggered acceptance.
