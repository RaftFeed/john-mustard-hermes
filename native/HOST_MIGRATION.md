# Native host migration

Owner authorization: 2026-11-03, continued 2026-11-04 (Asia/Jakarta).
Owner requested native Hermes on the VPS with direct non-root host tools.
This supersedes the older plan's owner sandbox requirement. GitHub history,
verified logical commits and single-consumer/data-writer/scheduler rules remain.

## Execution

- [x] Inventory live hybrid containers, operator gateway and candidate plugin.
- [x] Identify missing reminder migration, host configuration and media setup.
- [ ] Stage pinned upstream source and native plugin on host, WhatsApp disabled.
- [ ] Validate existing-schema business tools against copied DB/vault.
- [ ] Configure owner direct-host profile and restricted default/group profile.
- [ ] Preserve Fish voice and configure native inbound media providers.
- [ ] Inventory and migrate outstanding reminders/tasks into native cron without
      replaying delivered work; replace the single Sheets retry schedule.
- [ ] Validate native provider, media, profile access and worker delegation.
- [ ] Commit/push verified source/configuration changes.
- [ ] Drain hybrid, stop its scheduler and consumer, make final private backups.
- [ ] Start one native gateway/official bridge, verify service and owner workflow.
- [ ] Record active revision, remaining checks and rollback commands.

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
