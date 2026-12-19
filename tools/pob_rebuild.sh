#!/usr/bin/env bash
# Rebuild vendor/pob's local-integration branch from upstream + patches/pob/series/ (written by
# tools/pob_export_patches.sh): checkout an upstream ref, `git am -3` every patch, regenerate ModCache, commit it.
# Usage: tools/pob_rebuild.sh [upstream-ref]      default: the BASE the series was exported on
#        tools/pob_rebuild.sh origin/dev          rebase onto newer upstream (run `git -C vendor/pob fetch origin dev` first)
# The old branch is kept as local-integration-before-<timestamp>. If a patch doesn't apply (upstream changed the same
# lines, or merged that PR), the script stops inside `git am`: resolve and `git -C vendor/pob am --continue`, or
# `git -C vendor/pob am --skip` for a PR upstream has merged; then rerun with --finish to regenerate ModCache.
# Fresh clone: git clone https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git vendor/pob, then run this.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
pob="$root/vendor/pob"
G() { git -C "$pob" -c user.name=local -c user.email=local@localhost "$@"; }

finish() {
  bash "$root/tools/pob_headless.sh" "$root/tests/fixtures/ShadyKith-lvl57.xml" --regenerate-mod-cache >/dev/null
  if ! G diff --quiet -- src/Data/ModCache.lua; then
    G commit -q src/Data/ModCache.lua -m "LOCAL: regenerate ModCache after rebuilding from patches/pob"
  fi
  echo "local-integration rebuilt: $(G log --oneline -1)"
  echo "check: bash tools/pob_headless.sh builds/<Character>.xml --coverage   (each character)"
}
if [ "${1:-}" = "--finish" ]; then finish; exit 0; fi

ref="${1:-$(cat "$root/patches/pob/BASE")}"
[ -z "$(G status --porcelain --untracked-files=no)" ] || { echo "vendor/pob has uncommitted changes; commit or stash them first" >&2; exit 1; }
if G rev-parse -q --verify local-integration >/dev/null; then
  G branch "local-integration-before-$(date +%Y%m%d-%H%M%S)" local-integration
fi
G checkout -q -B local-integration "$ref"
G am -3 --keep-cr "$root"/patches/pob/series/*.patch
finish
