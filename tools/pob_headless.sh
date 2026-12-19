#!/usr/bin/env bash
# Run Path of Building (PoE2) headless on a decoded build XML and print stats + per-skill DPS.
# Usage: tools/pob_headless.sh builds/<name>.xml [@scenario.args] [configVar=value ...]
#          [--coverage|--skills|--main=X --mods=A,B|--parse=LINE|--quest-stats=LINE|LINE]  (see README.md)
#        tools/pob_headless.sh builds/<name>.xml --regenerate-mod-cache
#   --regenerate-mod-cache rebuilds vendor/pob/src/Data/ModCache.lua from the current (patched) mod parser.
#   Run it after merging PRs or patching ModParser.lua: PoB otherwise serves stale cached parse results.
# POB_DIR and LUAJIT default to the copies in this project's vendor/ folder.
#        tools/pob_headless.sh --import <CharacterName> [--league-check]
#   --import fetches the character from GGG's API with PoB's own import code (first run opens GGG's login
#   in the Windows browser; authorize within 60 s) and writes builds/<Name>.xml + builds/raw/<Name>-*.json.
#        tools/pob_headless.sh --oracle builds/<name>.xml [@scenario.args] [configVar=value ...]
#   --oracle keeps PoB running and answers JSON queries on stdin (see tools/pob_oracle.lua); used by tools/sim.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"
# this checkout's own vendor/pob, in step with patches/pob (built / rebuilt when needed; see tools/pob_sync.sh)
if [ -z "${POB_DIR:-}" ] && [ -z "${POB_SYNCED:-}" ]; then
  bash "$here/pob_sync.sh"
  export POB_SYNCED=1
fi
POB_DIR="${POB_DIR:-$root/vendor/pob}"
LUAJIT="${LUAJIT:-$root/vendor/luajit/src/luajit}"
if [ "${1:-}" = "--import" ]; then
  cd "$POB_DIR/src"
  LUA_PATH="$here/shim/?.lua;../runtime/lua/?.lua;../runtime/lua/?/init.lua;./?.lua" \
  LUA_CPATH="/usr/lib/x86_64-linux-gnu/lua/5.1/?.so" \
    timeout 300 "$LUAJIT" "$here/pob_import.lua" "$2" "$root" "${@:3}"
  exit $?
fi
script="pob_run.lua"
limit=900
if [ "${1:-}" = "--oracle" ]; then
  script="pob_oracle.lua"
  limit=0
  shift
fi
xml="$(realpath "$1")"
regen=0
rest=()
add_arg() {
  if [ "$1" = "--regenerate-mod-cache" ]; then regen=1; else rest+=("$1"); fi
}
for a in "${@:2}"; do
  if [ "${a:0:1}" = "@" ]; then
    # @file: read one argument per line; blank lines and lines starting with # are skipped
    while IFS= read -r line || [ -n "$line" ]; do
      line="${line%%$'\r'}"
      [[ -z "${line// }" || "${line:0:1}" = "#" ]] && continue
      add_arg "$line"
    done < "${a:1}"
  else
    add_arg "$a"
  fi
done
cd "$POB_DIR/src"
if [ "$regen" = 1 ]; then export REGENERATE_MOD_CACHE=1; fi
LUA_PATH="$here/shim/?.lua;../runtime/lua/?.lua;../runtime/lua/?/init.lua;./?.lua" \
  timeout "$limit" "$LUAJIT" "$here/$script" "$xml" ${rest[@]+"${rest[@]}"}
