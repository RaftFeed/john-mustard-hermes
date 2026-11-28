# John as a coding assistant

Production moved to native host Hermes on 2026-11-04. Owner coding now runs
directly on the VPS as the non-root service user. The instructions below describe
the retained legacy hybrid runtime; do not re-enable it while `john-native` serves
WhatsApp. Current operational state and rollback: `native/HOST_MIGRATION.md`.

Owner DMs can use Hermes native terminal/process, file read/write/patch/search,
task planning, and native skill tools. Other DMs and groups retain their scoped
John tools and never receive the native toolset. Both the authenticated bot turn
and the bridge operator configuration must enable native tools.

Terminal and file operations use Hermes' SSH backend into `agent-workspace`,
an unprivileged Docker sandbox. There are no published ports, production checkout,
bot database, WhatsApp state, provider credentials, or Docker socket mounts.
The sandbox has Node 24, Git, ripgrep, Python, pip/venv and curl. Extra project
dependencies may be installed in the workspace as that project's rules permit.

Persistent state:

- `data/agent-workspace`: project files, clones, test output and handover files.
- `data/agent-skills`: agent-created native skills and their scripts/references.
- `data/agent-ssh`: dedicated sandbox client and pinned host keys, never GitHub credentials.

John's existing SQLite notes, tasks, reminders and logbooks remain authoritative.
In basic native mode memory is disabled; advanced mode below enables persistent project memory. Native task plans and process handles are per turn.
Save work/handover files when a task exceeds the 20-call / 10-minute owner budget.
The worker is not a durable background job service. Private repositories and
remote pushes require separately provisioned access; no production credentials
are reused. Files under `/john-skills` are an owner-only read-only skill catalog;
new native skills are written under `/skills`.

## Setup

Run from the Hermes checkout on the server:

```sh
bash scripts/setup-agent-workspace.sh
docker compose --project-directory . -f deploy/docker-compose.yml -f deploy/compose.hermes-whatsapp.yml \
  -f deploy/compose.vps-shared.yml -f compose.vps-runtime.yml -f deploy/compose.agentic.yml \
  --profile agentic up -d --no-deps --build agent-workspace hermes-chat
```

The setup script uses sudo for the dedicated client-key ownership when the host
login UID differs from the container's UID 1000. It never prints private keys.

Set `HERMES_NATIVE_TOOLS_ENABLED=true` in the bot's private runtime environment
and recreate the bot through the normal CI/CD path. The bridge also requires
the explicit opt-in overlay above. Keep that overlay on future bridge rebuilds.
Setup records the opt-in in `data/agentic.enabled`. CI/CD always updates the bot
and also rebuilds the bridge/sandbox when their source or Compose/deploy files
change. Native rebuilds run SSH health, bridge tests and a coding/skill smoke
test. The dedicated keys must already exist; CI never provisions credentials.
To disable native access, unset the bot flag and recreate it; existing
workspace/skills files remain in place.

`skill-factory` and `agentic-coding` are seeded once into the native skill store.
Existing versions are preserved. Native skill changes persist across bridge
restarts. Native tool telemetry records only tool name, success and duration;
arguments and outputs are not copied into the activity table.
# Advanced owner runtime

Set `HERMES_ADVANCED_TOOLS_ENABLED=true` in the VPS `.env` with the agentic
Compose overlay after rebuilding both workspace and bridge. Owner turns then run
the pinned Hermes runtime **inside the SSH workspace** with a local terminal.
Groups keep the ephemeral bridge runtime. Browser Python never executes in the
shared bridge. No production secrets or checkout are mounted in the workspace.

The workspace now includes headless Chromium (private loopback CDP, dedicated
profile), TypeScript 5.9.3, typescript-language-server 6.0.2 and pyright 1.1.414.
Browser scratch files/screenshots persist under `/workspace/.browser/<session-key>`.
These are sandbox executables; the Node application still has zero dependencies.
Browser, file checkpoints, LSP diagnostics, one delegated child, session search
and project memory are enabled for owner DM only. Child iterations are bounded;
all provider calls still pass through John's scoped callback and cascade budget.
Native delegation is joined within the current HTTP turn so child results arrive
before the worker exits; durable background work uses the job scheduler below.

`data/agent-state` contains owner SessionDB, shared owner memories and checkpoints.
Each turn receives a fresh temporary callback configuration; no provider keys are
stored there. Workspace contents and owner transcripts are readable by the owner
agent. Back up this directory together with workspace and skills as private data.
`#agent new-session` starts fresh context; old sessions remain searchable.

Durable jobs use the existing John SQLite database and scheduler:

- `#agent start <instruction>`: one background turn.
- `#agent goal <instruction>`: up to three turns by default (tool maximum 12).
- `#agent schedule 0 7 * * * | <instruction>`: recurring 07:00 WIB job.
- `#agent list`, `#agent status <id>`: deterministic status, no model call.
- `#agent pause <id>`, `#agent resume <id>`, `#agent cancel <id>`.

Natural language uses owner-only `manageAgentJobs`. Jobs cannot recursively create
jobs. Only one background job runs at once; owner chat may temporarily occupy the
native worker. Jobs retry capacity errors, but uncertain failures require review.
Expired leases recover after restart with an explicit instruction to inspect prior
effects before continuing. Cancellation requests terminate the owner worker and
revoke its MCP lease; already completed actions are not undone and an independently
spawned shell process may take its own timeout to exit. Resume after checking state.
No schedules are created automatically. Reports go only to the originating owner
DM; `notify:false` disables final job reports.

Hermes automatically checkpoints native file edits. Manual commands inside a turn:
`python /bridge/workspace_admin.py checkpoint|snapshots|diagnostics --project /workspace/repo`.
Restore with `restore --project /workspace/repo --snapshot HASH`; native safe restore
preserves detected user edits and can report conflicts. Diagnostics run tsc/pyright
when matching project files exist. Tests still determine whether code works.

Weekly skill curator maintenance runs after two idle hours, sharing the owner
runtime lock. It only archives eligible agent-created skills, retains reversible
archives, leaves built-ins alone, and disables model-based consolidation.

## Single conversation runtime

All conversation turns use Hermes, including images, videos, documents and voice notes.
Hermes reads turn-scoped attachments with `analyzeAttachment` and can then continue
with its coding tools in the same turn. Analysis does not execute tools itself.
The current attachment is read before reasoning starts, and its observations or
transcription enter the newest context. Analysis failures are reported explicitly;
the agent does not search the host for a replacement viewer or expired media file.
Supported images, videos, audio, PDF and plain text are limited to 10 MiB each, at most
two attachments and two analyses per turn. Unsupported inputs fail explicitly.
Provider/model failover remains John's callback; there is no legacy agent fallback.

`#agent new-session` also resets automatically supplied WhatsApp context without
deleting history. Background jobs cannot send direct messages; their reports use
the scheduler's notifier to the originating owner DM. VPS administration remains
an explicitly configured owner-only remote tool, separate from sandbox terminal.
