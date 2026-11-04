# Native host migration

Owner authorization: 2026-11-03, continued 2026-11-04 (Asia/Jakarta).
Owner requested native Hermes on the VPS with direct non-root host tools.
This supersedes the older plan's owner sandbox requirement. GitHub history,
verified logical commits and single-consumer/data-writer/scheduler rules remain.

## Execution

- [x] Inventory live hybrid containers, operator gateway and candidate plugin.
- [x] Identify missing reminder migration, host configuration and media setup.
- [x] Stage pinned upstream source and native plugin on host, WhatsApp disabled.
- [x] Validate existing-schema business tools against copied DB/vault.
- [x] Configure owner direct-host profile and restricted default/group profile.
- [x] Preserve Fish voice and configure native inbound media providers.
- [x] Inventory and migrate outstanding reminders/tasks into native cron without
      replaying delivered work; replace the single Sheets retry schedule.
- [x] Validate native provider, media and profile access; live WA worker remains a post-cutover check.
- [x] Commit/push verified source/configuration changes (`4013945`).
- [x] Drain hybrid, stop its scheduler and consumer, make final private backups.
- [x] Start one native gateway/official bridge, verify health and owner data access.
- [x] Record active revision, remaining checks and rollback commands.

## Baseline and scope

Production checkout baseline `9735cb4`; candidate John source branch
`codex/john-delegate-opencode`. Source pin is recorded by `upstream.lock.json`.
Existing operator gateway is separate and continues serving the hybrid until
cutover. Provider gateway and unrelated VPS workloads stay available.

Candidate runtime lives below the operator's `.local/share/john-native` with a
dedicated Hermes home. No second bridge using the live WA credentials may start
while the hybrid consumer is running. Candidate tests use copied data and synthetic
transport; no unsolicited messages to other people.

Preserve pre-existing `runner/Dockerfile` modifications and untracked work.
The pre-existing speech-provider test imports a missing `john.speech` module;
native voice compatibility must be implemented without deleting/weakening it.

## Rollback boundary

Keep exact old containers/images, config and paired WA session backup. Stop the
native gateway and bridge before restarting the old consumer/scheduler. Do not
restore an old database over new user writes. Native business code uses the
existing schema, so ordinary rollback reuses the current data after verifying
there is only one writer. Pause native cron before resuming legacy scheduling.
## Cutover record — 2026-11-04

Active source: `40139453e0aedc75d4f99543d4a80456c3f9dbdd`.
Service: `systemctl --user status john-native`. Installation root:
`$HOME/.local/share/john-native`; private WhatsApp health port: 3010.
Health reported connected with the expected native session directory.

Final private backup: `backups/20261104-120113/business` under the installation.
All 91 manifest files passed checksum and SQLite integrity verification.
WA session/config backups are alongside it. Earlier failed cutover attempts
restored the hybrid runtime before the final successful cutover.

Legacy bot, scheduler, WA bridge, Hermes bridge and workspace containers are
retained stopped with restart policy disabled. Previous policies were saved
privately. The old user `hermes-gateway` operator service is disabled/stopped.
Provider proxy and unrelated workloads remain available.

Owner task, note and agenda reads passed using the transport-verified owner LID.
Native cron contains migrated deadlines, reminders/events, daily digest and Sheets
retry. The legacy durable-agent-job table contained no jobs.

Verification: 92 native tests passed on host; `npm test` passed (301 Node tests,
module self-tests, runner and 11 bridge tests). Fish synthesis, local STT, model
response, Baileys import and plugin loading were exercised. Local STT can
misrecognize technical words; do not invent unclear VN values. No outbound WA
test message was sent; a new owner message is the remaining delivery check.

Rollback: stop/disable `john-native`, confirm its bridge exited, then start the
retained legacy WA, bot and scheduler containers plus the old Hermes bridge and
workspace. Check only one consumer before restoring recorded restart policies.
Reuse current DB/vault, never overwrite new user writes with the old backup.
Credential changes may require synchronizing sessions while both bridges are off.

A repository-scoped GitHub write deploy key was provisioned; SSH auth and push
dry-run succeeded. No branch was created by that dry-run. Native deployment-mode
variable is `native-host`. Task-branch deployment changes must be integrated
before legacy CI deployment is re-enabled; it must not revive the hybrid runtime.

Post-cutover agent smoke: the owner native Hermes agent called terminal directly
and ran configured OpenCode, returning `NATIVE_DIRECT_WORKER_OK`, exit 0, session
`ses_e598d3020ffelyUkBsoIiPljSw`. No host-operator intermediary was used. The legacy
forced-command CI receiver now rejects deployment while `data/native.enabled`
exists, preventing an old main-branch workflow from reviving hybrid containers.
