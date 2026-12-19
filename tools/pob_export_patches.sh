#!/usr/bin/env bash
# Export vendor/pob's local-integration branch (upstream dev + merged PRs + LOCAL PATCH commits) as a linear patch
# series in patches/pob/, so it can be rebuilt from upstream alone (tools/pob_rebuild.sh).
#   - each PR merge becomes one patch: the merge's diff against its first parent, so conflict resolutions are kept;
#   - each LOCAL PATCH commit becomes one patch;
#   - LOCAL "regenerate ModCache" commits are skipped and ModCache.lua is left out everywhere (it's regenerated).
# Also writes patches/pob/BASE (the upstream commit the series applies to) and checks that replaying the series on
# BASE reproduces local-integration exactly (ModCache excepted). Run it after every new LOCAL PATCH or PR merge.
# Usage: tools/pob_export_patches.sh
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
pob="$root/vendor/pob"
out="$root/patches/pob"
tmp="${CLAUDE_JOB_DIR:+$CLAUDE_JOB_DIR/tmp}"; tmp="$(mktemp -d "${tmp:-/tmp}/pobexport.XXXXXX")"
G() { git -C "$pob" -c color.ui=never "$@"; }
GW() { git -C "$tmp/wt" -c color.ui=never -c core.abbrev=8 -c user.name=local -c user.email=local@localhost "$@"; }
EXCL=(-- . ':(exclude)src/Data/ModCache.lua')

tip=$(G rev-parse local-integration)
# upstream history present (the main checkout): where local-integration left origin/dev; a snapshot clone
# (tools/pob_sync.sh): patches/pob/BASE
base=$(G merge-base local-integration origin/dev 2>/dev/null || cat "$out/BASE")
G worktree add -q --detach "$tmp/wt" "$base"
trap 'git -C "$pob" worktree remove --force "$tmp/wt" >/dev/null 2>&1 || true; rm -rf "$tmp"' EXIT

# replay first-parent history on BASE as plain commits
for c in $(G rev-list --reverse --first-parent "$base..$tip"); do
  subj=$(G log -1 --format=%s "$c")
  if [ "$(G rev-list --no-walk --count --merges "$c")" = 1 ]; then
    pr=$(echo "$subj" | sed -n "s/^Merge branch 'pr-\([0-9]*\)'.*/\1/p")
    [ -n "$pr" ] || { echo "unexpected merge: $subj" >&2; exit 1; }
    head=$(G rev-parse "$c^2")
    G diff --no-color --binary "$c^1" "$c" "${EXCL[@]}" > "$tmp/d"
    if [ -s "$tmp/d" ]; then
      GW apply --index "$tmp/d"
      GW commit -q --date="$(G log -1 --format=%aD "$c")" -m "PR #$pr: $(G log -1 --format=%s "$head")" \
        -m "Upstream PR https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/$pr, head $head, merged into local-integration as $c (diff against the first parent, so it includes the merge's conflict resolution)."
    fi
  elif [[ "$subj" == "LOCAL: regenerate ModCache"* ]]; then
    continue
  else
    G diff --no-color --binary "$c^" "$c" "${EXCL[@]}" > "$tmp/d"
    [ -s "$tmp/d" ] || continue
    GW apply --index "$tmp/d"
    # the commit's own message and date, so exporting again (from any checkout's rebuilt vendor/pob) gives the same patch
    G log -1 --format=%B "$c" > "$tmp/msg"
    GW commit -q --date="$(G log -1 --format=%aD "$c")" -F "$tmp/msg"
  fi
done

# the replay must reproduce the branch
if ! git -C "$tmp/wt" diff --quiet "$tip" "${EXCL[@]}"; then
  echo "replayed series differs from local-integration:" >&2; git -C "$tmp/wt" diff --stat "$tip" "${EXCL[@]}" >&2; exit 1
fi

rm -rf "$out/series"; mkdir -p "$out/series"
GW format-patch -q -N --zero-commit --no-signature -o "$out/series" "$base..HEAD"   # -N: no "n/m", stable
echo "$base" > "$out/BASE"
echo "$tip" > "$out/EXPORTED_FROM"
echo "exported $(ls "$out/series" | wc -l) patches on BASE ${base:0:8} (local-integration ${tip:0:8}) to patches/pob/series/"
ls "$out/series"
