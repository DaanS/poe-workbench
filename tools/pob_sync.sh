#!/usr/bin/env bash
# Keep this checkout's own vendor/pob in step with patches/pob/ (BASE + series/), the repo's record of every PoB PR and
# LOCAL PATCH. Every checkout (the main one and each git worktree) has its own vendor/pob, so a PoB patch is an
# ordinary change on a branch (tools/pob_patch.sh) and reaches other checkouts when the branch is merged: their next PoB
# run rebuilds automatically. Run by tools/pob_headless.sh and tools/sim/oracle.py before PoB starts; fast when nothing
# changed. Usage: tools/pob_sync.sh [--quiet]      (POB_SYNCED=1 in the environment: callers skip it)
#
#   - no vendor/pob: clone BASE from GitHub and apply the series (a minute or two, once per checkout). In a worktree,
#     link vendor/luajit (a binary) and builds/cache (keyed by content) to the main checkout's. An old-style `vendor`
#     symlink is replaced. Never runs git in another checkout.
#   - patches/pob changed since the last sync (merge, branch switch, pull) and vendor/pob is clean: rebuild it with
#     tools/pob_rebuild.sh (the old branch is kept as local-integration-before-<time>).
#   - uncommitted changes in vendor/pob (a patch in progress): left alone, with a note.
#   - vendor/pob has commits patches/pob doesn't have (committed, not exported): left alone; run tools/pob_patch.sh.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
pob="$root/vendor/pob"
UPSTREAM=https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git
quiet=0; [ "${1:-}" = "--quiet" ] && quiet=1
say() { [ "$quiet" = 1 ] || echo "pob_sync: $*" >&2; }
G() { git -C "$pob" -c user.name=local -c user.email=local@localhost "$@"; }
export POB_SYNCED=1                                     # PoB runs inside a rebuild don't sync again

# the main checkout (differs from $root in a git worktree)
common="$(git -C "$root" rev-parse --path-format=absolute --git-common-dir)"
main="$(dirname "$common")"

# --- setup: vendor/ of this checkout ----------------------------------------------------------------------------------
if [ -L "$root/vendor" ]; then
  say "replacing the vendor symlink by this checkout's own vendor/ (PoB patches stay per checkout)"
  rm "$root/vendor"
fi
mkdir -p "$root/vendor"
if [ ! -e "$root/vendor/luajit" ] && [ "$main" != "$root" ] && [ -x "$main/vendor/luajit/src/luajit" ]; then
  ln -s "$main/vendor/luajit" "$root/vendor/luajit"
fi
if [ ! -e "$root/builds/cache" ] && [ "$main" != "$root" ] && [ -d "$main/builds/cache" ]; then
  ln -s "$main/builds/cache" "$root/builds/cache"     # keyed by content, safe to share
fi

exec 9>"$root/vendor/.pob-sync.lock"
flock 9                                                 # parallel oracles: one sync at a time

if [ ! -d "$pob/.git" ]; then
  # from GitHub, never from another checkout's vendor/pob (each checkout's git stays its own): one snapshot of BASE,
  # file contents fetched as needed; tools/pob_rebuild.sh below applies the series
  say "cloning PoB's BASE from GitHub into vendor/pob (once per checkout)"
  base="$(cat "$root/patches/pob/BASE")"
  git init -q "$pob"
  G remote add origin "$UPSTREAM"
  G fetch -q --depth 1 --filter=blob:none origin "$base"
  G checkout -q -B local-integration "$base"
fi

# --- in step with patches/pob? ----------------------------------------------------------------------------------------
want="$(cat "$root/patches/pob/BASE" "$root"/patches/pob/series/*.patch | sha256sum | cut -c1-16)"
marker="$pob/.git/pob-sync"
tree="$(G rev-parse 'HEAD^{tree}')"
read -r had_series had_tree < "$marker" 2>/dev/null || { had_series=; had_tree=; }

if [ -n "$(G status --porcelain --untracked-files=no)" ]; then
  [ "$want" = "$had_series" ] || say "vendor/pob has uncommitted changes (a patch in progress?): not synced with patches/pob"
  exit 0
fi
if [ "$want" = "$had_series" ]; then
  [ "$tree" = "$had_tree" ] && exit 0
  echo "pob_sync: vendor/pob has commits that patches/pob doesn't (committed, not exported): run tools/pob_patch.sh" >&2
  exit 0
fi
# first sync of an existing vendor/pob: already the exported branch (ModCache aside)?
exported="$(cat "$root/patches/pob/EXPORTED_FROM" 2>/dev/null || true)"
if [ -z "$had_series" ] && [ -n "$exported" ] && G cat-file -e "$exported^{commit}" 2>/dev/null \
   && G diff --quiet "$exported" HEAD -- . ':(exclude)src/Data/ModCache.lua'; then
  echo "$want $tree" > "$marker"
  exit 0
fi
if [ -n "$had_tree" ] && [ "$tree" != "$had_tree" ]; then
  echo "pob_sync: patches/pob changed AND vendor/pob has unexported commits; not rebuilding. Export them" \
       "(tools/pob_patch.sh) and merge, or rebuild by hand: tools/pob_rebuild.sh" >&2
  exit 1
fi
say "patches/pob changed: rebuilding this checkout's vendor/pob"
base="$(cat "$root/patches/pob/BASE")"
G cat-file -e "$base^{commit}" 2>/dev/null || G fetch -q --depth 1 --filter=blob:none origin "$base"
bash "$root/tools/pob_rebuild.sh" >&2
echo "$want $(G rev-parse 'HEAD^{tree}')" > "$marker"
