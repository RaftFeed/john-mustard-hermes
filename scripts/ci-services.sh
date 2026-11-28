#!/usr/bin/env bash
# stdin: git diff --name-only; args: native workspace opt-in and forced rebuild.
set -euo pipefail
native=${1:-false}
force=${2:-false}
[[ $native == true || $native == false ]] && [[ $force == true || $force == false ]] || exit 64
bridge=false
workspace=false
if [ "$force" = true ]; then bridge=true; workspace=true; fi
while IFS= read -r path || [ -n "$path" ]; do
  case "$path" in
    deploy/docker-compose.yml|deploy/compose.*.yml|.github/workflows/deploy.yml|scripts/ci-*.sh)
      bridge=true; workspace=true ;;
    hermes_bridge/*|.dockerignore) bridge=true; workspace=true ;;
    scripts/test-agentic-runtime.py) bridge=true ;;
    agent_workspace/*) workspace=true ;;
  esac
done
if [ "$native" = true ] && [ "$workspace" = true ]; then printf '%s\n' agent-workspace; fi
if [ "$bridge" = true ]; then printf '%s\n' hermes-chat; fi
printf '%s\n' bot
