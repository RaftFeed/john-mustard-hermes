# John as a coding assistant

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
Native memory is disabled; native task plans and process handles are per turn.
Save work/handover files when a task exceeds the 20-call / 10-minute owner budget.
The worker is not a durable background job service. Private repositories and
remote pushes require separately provisioned access; no production credentials
are reused. Files under `/john-skills` are an owner-only read-only skill catalog;
new native skills are written under `/skills`.

## Setup

Run from the Hermes checkout on the server:

```sh
bash scripts/setup-agent-workspace.sh
docker compose -f docker-compose.yml -f compose.hermes-whatsapp.yml \
  -f compose.vps-shared.yml -f compose.vps-runtime.yml -f compose.agentic.yml \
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
