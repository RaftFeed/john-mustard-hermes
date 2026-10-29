#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p data/agent-ssh data/agent-workspace data/agent-skills data/agent-state
if [ ! -f data/agent-ssh/client ]; then
  ssh-keygen -q -t ed25519 -N '' -f data/agent-ssh/client
fi
if [ ! -f data/agent-ssh/host ]; then
  ssh-keygen -q -t ed25519 -N '' -f data/agent-ssh/host
fi
# Pin the sandbox host identity before the first connection; no network trust-on-first-use.
{ printf '[agent-workspace]:2222 '; cat data/agent-ssh/host.pub; } > data/agent-ssh/known_hosts.new
mv data/agent-ssh/known_hosts.new data/agent-ssh/known_hosts
chmod 600 data/agent-ssh/host
chmod 644 data/agent-ssh/known_hosts
# Bind-mounted keys must belong to the container account, not the host's login UID.
owner_command=()
if [ "$(id -u)" != 0 ] && [ "$(id -u)" != 1000 ]; then owner_command=(sudo); fi
"${owner_command[@]}" chown 1000:1000 data/agent-ssh/client data/agent-ssh/client.pub
"${owner_command[@]}" chmod 600 data/agent-ssh/client
"${owner_command[@]}" chmod 644 data/agent-ssh/client.pub
"${owner_command[@]}" chown 1000:1000 data/agent-state
"${owner_command[@]}" chmod 700 data/agent-state
touch data/agentic.enabled
echo 'Dedicated workspace keys and persistent directories are ready.'
