# John dashboard with native Hermes controls

The original John dashboard is the product UI. Preserve its frontier style,
Google login through Cloudflare Access, welcome page and existing feature pages.
Do not replace it with the upstream Hermes SPA or introduce another password.

## Active web runtime

The domain routes `/dashboard` through the existing Access policy to loopback
4600. `john-dashboard.service` runs `native/scripts/john_dashboard.mjs`, which
loads only the original dashboard modules and shared SQLite store. It never
starts the old bot, WhatsApp polling, webhook handler or legacy scheduler.
The independent `john-native` gateway still owns WhatsApp and cron delivery.

The temporary `john-native-dashboard` and `john-dashboard-proxy` services are
disabled. Their tracked files describe the rejected intermediate deployment,
not the desired web runtime. Their private credential file is unused.

The dashboard has an additional Hermes page in the existing visual system:
owner sessions, native cron list/pause/resume/run, curated memory readout and
model/plugin information. Running a job requires an explicit confirmation.
All adapter operations run after the existing owner session and CSRF checks.
The fixed-operation Python helper never serializes provider configuration or
OAuth credentials. It uses the owner profile, not group privileges.

## Preserved features and compatibility

Tasks, agenda, notes, Vault, contacts, logbooks, skill/proposal history, prompt
history and MCP pages remain in the original UI. Data stays in the existing
SQLite/Vault locations; no business records are copied into a second database.
Task/agenda writes invoke native cron reconciliation. If reconciliation fails,
the response states that data may already be saved, rather than claiming success.

The prompt editor now reads/writes both native SOUL files, with optimistic
revision checking and history/rollback. It edits John's persona layer, not the
upstream core system prompt. Native runtime is the only engine choice.

Known conflicts, also shown in the Hermes page:

- Legacy MCP editor stores its registry in SQLite; native Hermes uses its own
  configuration. Existing pages are retained but native MCP application still
  needs a dedicated adapter. Do not claim the change applies to native turns.
- Legacy skill registry/versioning and native profile skills differ. Retain the
  original skill data/history; do not bulk overwrite profile skills. Native
  skill editing/import remains a follow-up adapter requirement.
- Old activity rows are historical; native session metadata is listed separately.
  Current native turns do not automatically populate legacy dashboard_run rows.
- Legacy agent/engine restarts would conflict with the native gateway. Do not
  restart a second WhatsApp consumer or scheduler to make a status badge green.
- Non-owner/group scheduling is restricted by the active native profile policy.
  This dashboard does not expand WhatsApp users' privileges.

This increment restores the original UI and adds selected native controls. It
is not full upstream dashboard feature parity: provider/OAuth setup, chat console,
plugin installation, full session transcripts and memory editing are not exposed
by the new page. They must be integrated into John's UI rather than substituted
as an unrelated frontend.

## Operation and verification

Install a commit-addressed archive of `src`, `dashboard`, `native/plugins` and
these dashboard scripts under the native installation, point `dashboard-release`
to it, install `native/host/john-dashboard.service` and enable that user service.
The unit loads existing private dashboard Access configuration from the legacy
installation's `.env`; credentials never enter Git. Keep the backend loopback-only.

Verify root and John assets return 200; `/dashboard/api/session` returns 401
without an Access JWT; `/dashboard` invokes Google/Cloudflare Access publicly.
Check native gateway/WhatsApp health separately. Regression tests cover adapter
auth/CSRF, partial mutation failures and bounded native operations. Do not count
an unauthenticated public smoke probe as an owner browser acceptance test.
