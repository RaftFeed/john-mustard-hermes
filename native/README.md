# Native Hermes John

Production cutover completed on 2026-11-04 to the dedicated non-root host service
`john-native`. See [HOST_MIGRATION.md](HOST_MIGRATION.md) for the active commit,
verification, backups and rollback. Owner terminal/OpenCode now execute directly
on the VPS. The restricted profile does not receive owner host tools. Legacy
containers are retained stopped; do not start another WhatsApp consumer.

The sections below preserve historical candidate/probe findings. Their earlier
"not installed" and "production hybrid" statements describe the pre-cutover state.

This directory contains the active native John plugin and compatibility tests.
Hybrid probe findings below are historical, not instructions to activate another
runtime. Workflow release `63bc402` activation was recorded on 2026-11-11;
see [WORKFLOW.md](WORKFLOW.md) for continuity and pending incoming acceptance.

## Run the probes

Use a Hermes Python 3.14 environment with upstream dependencies installed and the
source revision in `upstream.lock.json`. Pass that source tree to the test runner.
The tests check hashes of the relevant upstream modules before importing them;
a mismatch fails the run instead of silently testing another revision.

```powershell
$env:HERMES_SOURCE = (Resolve-Path .runtime/upstream/NousResearch-hermes-agent-4e724cc).Path
.runtime/venv/Scripts/python.exe native/scripts/test_runtime.py --source $env:HERMES_SOURCE
npm test
```

```sh
python native/scripts/test_runtime.py --source /opt/hermes
```

The probes run actual upstream routing and `GatewayRunner._handle_message`.
Only the final agent call and external transport are replaced with spies; no
provider request or WhatsApp message is sent. Credential fixtures are synthetic.
The timeout probe injects an exception at the lifecycle boundary; it does not
claim to exercise a real abandoned worker or a wall-clock timeout.

## Verified on 2026-10-30

23 probes pass on Windows Python 3.14.8 and Linux Python 3.14.10. The Linux run
used the existing bridge image in a disposable container, with networking off,
read-only root filesystem and source mount, writable temporary storage, and no
production secrets, database or WhatsApp session mounts. The image's source Git
revision and all contract-file hashes match the lock.

- An explicit owner DM `chat_id` route does not match owner messages in a group.
  A sender-only `user_id` route does match those messages and must not be used
  as the owner privilege boundary.
- An explicit route to a profile that is not served is rejected.
- A routed consumer runs under the target profile's runtime home.
- Under multiplex semantics, an empty group credential scope does not borrow an
  owner API key from the ambient environment. Nested profile scopes restore the
  original home and credentials on exit.
- A tool registered only in the owner scope cannot be dispatched in group scope.
  This proves registry lookup isolation, not filesystem/sandbox isolation or
  end-to-end safety of cron/delegation. Those acceptance checks remain open.
- `#ping` is ordinary message text to native command parsing. A healthy
  post-admission plugin can consume it, but a callback exception or dispatch
  timeout lets it reach the agent. Pre-dispatch hook failure also lets it through.
- `/john ping` can use native plugin command dispatch. In the isolated fixtures,
  missing registration and handler failure produce a command response without an
  agent call. There must be no skill/bundle named `john` shadowing that command
  namespace; full busy-session and deployment-failure checks remain required.

The passing probes document observed upstream behavior. They do not mean the
current revision satisfies John's strict `#`-never-enters-LLM contract.

## Command migration decision

After reviewing these findings, the owner requested direct native integration
and deletion of obsolete commands. The old # prefix layer will be retired.
John business features become Hermes plugin tools callable through ordinary
conversation; useful slash commands may be registered without an obligatory
/john wrapper. Overlapping generic features use upstream built-ins. No core
prefix patch or JavaScript proxy is required.

## VPS inventory relevant to retirement

Read-only inspection confirmed the current `john-mustard-hermes-bot`,
`john-mustard-hermes-hermes-chat-1`, `john-mustard-hermes-whatsapp-1`,
`john-mustard-hermes-agent-workspace-1`, runner, scheduler, dashboard tunnel and
9Router containers are still present. Unrelated workloads were left alone.

The host gateway is an active **user** service:
`/home/ubuntu/.config/systemd/user/hermes-gateway.service`. System-level
`systemctl show` alone incorrectly suggests it is inactive. The current Node
extension `src/extensions/hermes.js` still exposes `manageRemoteServer` via
`HERMES_API_URL`, so this gateway must not be stopped before caller migration.

The upstream lock is for contract reproduction only. It is not a completed
security review or approval of that revision for native production deployment.

## Candidate data layer and backups

`plugins/john/store.py` opens an existing database in read/write mode without
creating an empty replacement or changing its schema. Scope comes from
`identity.py`, which validates the authenticated WhatsApp session and explicit
owner aliases. Database paths and owner configuration are operator settings,
not model tool arguments. This code is not yet installed in the live gateway.

The plugin now registers six business tools and an inbound evidence hook through
Hermes' native `register(ctx)` API. Logbooks retain book IDs, revision state,
original evidence and complete-only CSV/archive export. The Google client uses
fixed endpoints, rejects redirects, preserves per-book spreadsheet IDs, and
keeps dirty state after failed or outdated syncs. All required upstream plugin
validation checks pass; see `FEATURE_MAP.md` for the documented identity API
warning and the remaining runtime migration boundaries.

Backup commands (use private paths outside Git):

```sh
python native/scripts/backup.py --database /private/bot.db --vault /private/vault --destination /private/backups/new-snapshot
python native/scripts/verify_backup.py /private/backups/new-snapshot
```

SQLite backup captures committed WAL state. The vault is copied with a SHA-256
manifest; source symlinks are refused. A final cutover backup additionally
requires draining the writer/scheduler so the database and vault correspond to
the same application state. A failure may leave an incomplete destination;
do not restore a directory whose manifest verification fails. Configuration,
OAuth credentials and WhatsApp session backup are separate operational steps.
