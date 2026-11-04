#!/usr/bin/env bash
# Installed outside the checkout; the dedicated SSH key can invoke only this receiver.
set -euo pipefail
umask 077
if [[ ! ${SSH_ORIGINAL_COMMAND:-} =~ ^deploy\ ([0-9a-f]{40})$ ]]; then
  echo "Only deploy <commit SHA> is permitted." >&2
  exit 64
fi
sha=${BASH_REMATCH[1]}
repo=/home/ubuntu/john-mustard-hermes
if [ -f "$repo/data/native.enabled" ]; then
  echo "Native host is active; use the verified native release deployer. Hybrid deployment is disabled." >&2
  exit 69
fi
mkdir -p "$repo/data/ci-staging"
tmp=$(mktemp -d "$repo/data/ci-staging/incoming.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
head -c 209715201 > "$tmp/release.bundle"
if [ "$(stat -c %s "$tmp/release.bundle")" -gt 209715200 ]; then
  echo "Bundle exceeds 200 MiB." >&2
  exit 65
fi
cp "$repo/scripts/ci-deploy.sh" "$tmp/deploy.sh"
bash "$tmp/deploy.sh" "$tmp/release.bundle" "$sha"
