#!/bin/bash
# Pull the owner's reference repositories and copy only their Markdown into knowledge/.
# One way: the deploy keys are read-only and local edits are overwritten.
set -uo pipefail
umask 077
root=$1
failed=0

sync_repo() {  # <knowledge folder> <subfolder in the repository, or .>
    local clone="$root/references/$1" target="$root/knowledge/$1"
    git -C "$clone" fetch --quiet --depth 1 origin HEAD &&
        git -C "$clone" reset --quiet --hard FETCH_HEAD || return 1
    # An emptied repository must not wipe the copy.
    [ -n "$(find "$clone/$2" -name '*.md' -print -quit)" ] || return 1
    # Without -l, rsync skips symlinks.
    mkdir -p "$target" &&
        rsync -rt --delete --delete-excluded --prune-empty-dirs --chmod=D700,F600 \
            --exclude='.*' --include='*/' --include='*.md' --exclude='*' "$clone/$2/" "$target/"
}

sync_repo reels cards || { echo 'reels: sync failed' >&2; failed=1; }
sync_repo omaigoto . || { echo 'omaigoto: sync failed' >&2; failed=1; }
exit "$failed"
