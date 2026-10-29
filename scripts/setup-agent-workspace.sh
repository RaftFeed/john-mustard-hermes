#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p data/agent-ssh data/agent-workspace data/agent-skills
if [ ! -f data/agent-ssh/client ]; then
  ssh-keygen -q -t ed25519 -N '' -f data/agent-ssh/client
fi
if [ ! -f data/agent-ssh/host ]; then
  ssh-keygen -q -t ed25519 -N '' -f data/agent-ssh/host
fi
# Pin the sandbox host identity before the first connection; no network trust-on-first-use.
{ printf '[agent-workspace]:2222 '; cat data/agent-ssh/host.pub; } > data/agent-ssh/known_hosts
chmod 600 data/agent-ssh/client data/agent-ssh/host data/agent-ssh/known_hosts
chmod 644 data/agent-ssh/client.pub
echo 'Dedicated workspace keys and persistent directories are ready.'
