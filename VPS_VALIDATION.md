# VPS cutover — 21 October 2026

Hermes is active on `/home/ubuntu/john-mustard-hermes`, branch
`codex/hermes-migration`. The original checkout remains available for rollback.

## Verified

- Native WhatsApp pairing persisted and reconnected without a QR, including a
  restart of the production bridge after cutover.
- Original bot, WAHA, and scheduler are stopped. The new bot, WhatsApp bridge,
  Hermes worker, runner, and scheduler are running with restart policies.
- A consistent backup was captured after stopping the old writers:
  `/home/ubuntu/john-migration-backups/20261021T125710Z/john-original.tar.gz`.
  This private archive contains configuration/secrets; do not publish it.
- Database, vault, skills, configuration, and personality prompt were copied.
  SQLite integrity passed; pre-migration row counts were recorded beside the
  backup. The saved dashboard engine is explicitly `hermes`.
- Bot and Hermes HTTP health checks passed. WhatsApp reports connected and exposes
  its authenticated identity. A real provider request through John's unchanged
  model/key cascade returned a valid response.
- Media-cache write permissions were checked and corrected, including existing
  child directories. The bridge runs as UID 1000; the host ubuntu user is UID 1001.
- The new runner mounts the migrated vault. Only the existing 9router is shared;
  the original runner is left available for rollback.
- Local full `npm test` passed again before cutover: 175 Node tests, module and
  runner self-tests, and four Python bridge tests.

## Deployment

Three ARM64 runtime images were built from commit `0d6dbf1`. The host-only
`compose.vps-runtime.yml` selects these images plus the installed runner and
scheduler images, and sets the runner URL back to the new private runner.
It also mounts this checkout's scheduler crontab. Keep this overlay when
operating the deployment; do not run a plain `compose up` that starts duplicate
provider services.

```sh
cd /home/ubuntu/john-mustard-hermes
docker compose -f docker-compose.yml -f compose.hermes-whatsapp.yml \
  -f compose.vps-shared.yml -f compose.vps-runtime.yml --profile hermes \
  up -d --no-deps --no-build runner hermes-chat whatsapp bot scheduler
```

Dashboard listens only on VPS loopback port 4600. Use an SSH tunnel for access.
Dashboard credentials are in the private migration `.env`.

## Acceptance still needed

Real user DM/group mention/group reply, voice note/photo/PDF, quoted attachments,
file output, and reminder delivery have not yet been certified after cutover.
Send `#ping` and a regular chat from an allowed account first. Offline integration
and actual-provider checks do not replace account-level acceptance.
The first bridge startup briefly returned HTTP 502 while connecting; it recovered.
An initial historical video download failed on cache directory ownership; write
access is now verified, but that individual historical item was not replayed.

## Rollback

Stop the new consumers and scheduler before starting the old deployment:

```sh
cd /home/ubuntu/john-mustard-hermes
docker compose -f docker-compose.yml -f compose.hermes-whatsapp.yml \
  -f compose.vps-shared.yml -f compose.vps-runtime.yml --profile hermes \
  stop scheduler bot whatsapp hermes-chat runner
docker start john-mustard-waha john-mustard-bot john-mustard-scheduler
```

The old database is the pre-cutover state. Reconcile post-cutover tasks/reminders
and completed deliveries before rollback to avoid loss or duplicate reminders.
Never run both stacks' consumers/schedulers together.
