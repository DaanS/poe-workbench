#!/usr/bin/env bash
# Record a PoB change in one step: after editing files in this checkout's vendor/pob (e.g. src/Modules/ModParser.lua),
#   tools/pob_patch.sh "<what it fixes>"
# regenerates ModCache, commits the change as "LOCAL PATCH: <what>" (+ the ModCache commit), and exports the series to
# patches/pob/ (tools/pob_export_patches.sh). The patch is then an ordinary change in this checkout's patches/pob/:
# commit it with the rest, and other checkouts rebuild their vendor/pob on their next PoB run after the merge
# (tools/pob_sync.sh). Without a message: export commits already made.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
pob="$root/vendor/pob"
G() { git -C "$pob" -c user.name=local -c user.email=local@localhost "$@"; }
export POB_SYNCED=1                                     # don't rebuild under the patch being recorded
[ -d "$pob/.git" ] && [ ! -L "$root/vendor" ] || { echo "no own vendor/pob in this checkout: run tools/pob_sync.sh" >&2; exit 1; }

changed="$(G diff --name-only HEAD -- . ':(exclude)src/Data/ModCache.lua')"
if [ -n "$changed" ]; then
  [ -n "${1:-}" ] || { echo "vendor/pob has changes; give a message: tools/pob_patch.sh \"<what it fixes>\"" >&2; exit 1; }
  bash "$root/tools/pob_headless.sh" "$root/tests/fixtures/ShadyKith-lvl57.xml" --regenerate-mod-cache >/dev/null
  # shellcheck disable=SC2086
  G commit -q -m "LOCAL PATCH: $1" -- $changed
  if ! G diff --quiet -- src/Data/ModCache.lua; then
    G commit -q src/Data/ModCache.lua -m "LOCAL: regenerate ModCache after $1"
  fi
  echo "committed in vendor/pob: $(G log --oneline -1 --grep='^LOCAL PATCH')"
elif [ -n "${1:-}" ]; then
  echo "no changes in vendor/pob to commit" >&2; exit 1
fi
bash "$root/tools/pob_export_patches.sh"
want="$(cat "$root/patches/pob/BASE" "$root"/patches/pob/series/*.patch | sha256sum | cut -c1-16)"
echo "$want $(G rev-parse 'HEAD^{tree}')" > "$pob/.git/pob-sync"
echo "next: note the patch in MECHANICS.md, run tests/golden.py, commit patches/pob/ with the change"
