#!/usr/bin/env bash
# Refresh a character before any analysis: import from GGG (gear, tree, gems, level), sync quest rewards and enemy
# level from the game log, then print a short summary and what changed since the last refresh.
# Usage: bash tools/refresh.sh [CharacterName]   (default ShadyKith)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"
name="${1:-ShadyKith}"
build="$root/builds/$name.xml"
prev="$root/builds/raw/$name-previous.xml"
log="$root/builds/raw/$name-import.log"
mkdir -p "$root/builds/raw"
[ -f "$build" ] && cp "$build" "$prev"

echo "== Import $name from GGG (full log: builds/raw/$name-import.log)"
if ! bash "$here/pob_headless.sh" --import "$name" > "$log" 2>&1; then
  tail -n 15 "$log"
  echo "Import failed (see the log above). Nothing else was run."
  exit 1
fi
echo "imported builds/$name.xml"

echo
echo "== Quest rewards and enemy level from the game log"
python3 -I "$here/sync_progress.py" "$name"

echo
echo "== Build"
if [ -f "$prev" ]; then
  python3 -I "$here/build_summary.py" "$build" "$prev"
else
  python3 -I "$here/build_summary.py" "$build"
fi
