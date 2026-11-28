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
if [ -f data/native.enabled ]; then
  git merge --ff-only "$sha"
  native_root="$HOME/.local/share/john-native"
  "$native_root/python" -I native/scripts/deploy_host.py --repo "$repo" --sha "$sha" --root "$native_root"
  exit
fi
native=false
if [ -f data/agentic.enabled ]; then
  native=true
  for key in client client.pub host known_hosts; do
    [ -f "data/agent-ssh/$key" ] || { echo "Native workspace is opted in but not provisioned." >&2; exit 68; }
  done
fi
force=false
if [ "$previous" = "$sha" ]; then force=true; fi
selection=$(git diff --name-only "$previous" "$sha" | bash scripts/ci-services.sh "$native" "$force")
[ -n "$selection" ] || exit 65
mapfile -t services <<< "$selection"
for service in "${services[@]}"; do
  case "$service" in bot|hermes-chat|agent-workspace) ;; *) exit 65 ;; esac
done

compose() {
  local files=(--project-directory . -f deploy/docker-compose.yml -f deploy/compose.hermes-whatsapp.yml -f deploy/compose.vps-shared.yml -f compose.vps-runtime.yml)
  if [ "$native" = true ] && [ -f deploy/compose.agentic.yml ]; then files+=(-f deploy/compose.agentic.yml --profile agentic); fi
  if [ -n "${rollback_file:-}" ]; then files+=(-f "$rollback_file"); fi
  docker compose "${files[@]}" "$@"
}

# Preserve actual container images before a build overwrites their tags.
declare -A images=()
for service in "${services[@]}"; do
  container=$(compose ps -a -q "$service")
  if [ -n "$container" ]; then
    image=$(docker inspect -f '{{.Image}}' "$container")
    [[ $image =~ ^sha256:[0-9a-f]{64}$ ]] || exit 65
    images[$service]=$image
  fi
done

health() {
  local attempt
  for attempt in $(seq 1 30); do
    if curl -fsS --max-time 3 http://127.0.0.1:4600/health >/dev/null &&
       compose exec -T hermes-chat python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8780/health", timeout=3).read()' >/dev/null 2>&1; then
      if [ "$native" = false ] || compose exec -T hermes-chat ssh -p 2222 -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=3 \
          -i /home/bridge/.ssh/id_ed25519 agent@agent-workspace 'test "$(id -u)" = 1000 && node --version >/dev/null && git --version >/dev/null' >/dev/null 2>&1; then return 0; fi
    fi
    sleep 2
  done
  return 1
}

verify_native() {
  if [[ " $selection " == *hermes-chat* ]] || [[ " $selection " == *agent-workspace* ]]; then
    compose exec -T -e HERMES_ADVANCED_TOOLS_ENABLED=false hermes-chat python -m unittest discover -s /bridge -p 'test_*.py' || return 1
    if [ "$native" = true ]; then compose exec -T hermes-chat python - < scripts/test-agentic-runtime.py || return 1; fi
  fi
}

if [ "$(git branch --show-current)" != main ]; then git switch main; fi
git merge --ff-only "$sha"
switched=false
deploy() {
  # Build all selected services before stopping any running container.
  compose build "${services[@]}" || return 1
  switched=true
  compose up -d --no-deps --no-build --force-recreate "${services[@]}" || return 1
  health && verify_native
}
if deploy; then
  printf 'deployed-ok commit=%s previous=%s services=%s time=%s\n' "$sha" "$previous" "${services[*]}" "$(date -Is)" > data/ci-deploy.status
  echo "DEPLOYED $sha (${services[*]} verified)"
else
  echo "Deployment failed; restoring previous code and images $previous." >&2
  git switch --detach "$previous"
  rollback_file=
  if [ "$switched" = true ]; then
    available=$(compose config --services)
    rollback_file=$(mktemp "$repo/data/ci-staging/rollback.XXXXXXXX.json")
    trap 'rm -f -- "${rollback_file:-}"' EXIT
    restore=()
    printf '{"services":{' > "$rollback_file"
    separator=
    for service in "${services[@]}"; do
      if ! printf '%s\n' "$available" | grep -Fxq "$service"; then continue; fi
      restore+=("$service")
      if [ -n "${images[$service]:-}" ]; then
        printf '%s"%s":{"image":"%s","pull_policy":"never"}' "$separator" "$service" "${images[$service]}" >> "$rollback_file"
        separator=,
      fi
    done
    printf '}}\n' >> "$rollback_file"
    [ "${#restore[@]}" -gt 0 ] && compose up -d --no-deps --no-build --force-recreate "${restore[@]}" || {
      printf 'rollback-failed failed=%s previous=%s time=%s\n' "$sha" "$previous" "$(date -Is)" > data/ci-deploy.status
      exit 1
    }
  fi
  if health; then
    printf 'rolled-back failed=%s active=%s time=%s\n' "$sha" "$previous" "$(date -Is)" > data/ci-deploy.status
  else
    printf 'rollback-failed failed=%s previous=%s time=%s\n' "$sha" "$previous" "$(date -Is)" > data/ci-deploy.status
  fi
  exit 1
fi
