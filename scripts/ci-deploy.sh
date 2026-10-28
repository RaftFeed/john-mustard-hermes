#!/usr/bin/env bash
# Deploys only the already-tested commit delivered by GitHub Actions. No GitHub token on VPS.
set -euo pipefail
umask 077
repo=/home/ubuntu/john-mustard-hermes
bundle=${1:?bundle required}
sha=${2:?commit required}
[[ $sha =~ ^[0-9a-f]{40}$ ]] || exit 64
cd "$repo"
[ "$(git remote get-url origin)" = https://github.com/RaftFeed/john-mustard-hermes.git ] || exit 65
exec 9>data/.ci-deploy.lock
flock -n 9 || { echo "Another deploy is active." >&2; exit 75; }
git diff --quiet && git diff --cached --quiet || { echo "Tracked changes on VPS; refusing to overwrite them." >&2; exit 66; }
git bundle verify "$bundle"
[ "$(git bundle list-heads "$bundle" refs/heads/ci-release | cut -d' ' -f1)" = "$sha" ] || exit 65
git fetch --no-tags "$bundle" refs/heads/ci-release
[ "$(git rev-parse FETCH_HEAD)" = "$sha" ] || exit 65
previous=$(git rev-parse HEAD)
git merge-base --is-ancestor "$previous" "$sha" || { echo "Non-fast-forward deployment refused." >&2; exit 67; }
if [ "$(git branch --show-current)" != main ]; then
  git switch main
fi
git merge --ff-only "$sha"
compose=(docker compose -f docker-compose.yml -f compose.hermes-whatsapp.yml -f compose.vps-shared.yml -f compose.vps-runtime.yml)
health() {
  for attempt in $(seq 1 30); do
    if curl -fsS --max-time 3 http://127.0.0.1:4600/health >/dev/null; then return 0; fi
    sleep 2
  done
  return 1
}
if "${compose[@]}" up -d --no-deps --build --force-recreate bot && health; then
  printf 'deployed-ok commit=%s previous=%s time=%s\n' "$sha" "$previous" "$(date -Is)" > data/ci-deploy.status
  echo "DEPLOYED $sha (Hermes health OK)"
else
  echo "Deployment failed; restoring previous code $previous." >&2
  git switch --detach "$previous"
  if "${compose[@]}" up -d --no-deps --build --force-recreate bot && health; then
    printf 'rolled-back failed=%s active=%s time=%s\n' "$sha" "$previous" "$(date -Is)" > data/ci-deploy.status
  else
    printf 'rollback-failed failed=%s previous=%s time=%s\n' "$sha" "$previous" "$(date -Is)" > data/ci-deploy.status
  fi
  exit 1
fi
