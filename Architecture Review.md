# Architecture review (2026-12-19)

Scope: `CLAUDE.md`, `README.md`, `ARCHITECTURE.md`, `MECHANICS.md`, all of `tools/sim/`, `tools/pob_oracle.lua`,
`tools/pob_import.lua`, `tools/pob_headless.sh`, `tools/refresh.sh`, and how the question scripts (`tools/sim_*.py`)
and searches (`tree_value.py`, `tree_search.py`, `support_search.py`) wire up the simulator. Read-only review; line
numbers are as of this date. Nothing below has been changed yet.

## Verdict

The design is sound. PoB computes single hits, a Python simulator handles everything over time, one cached oracle
process sits between them, and the searches run on top of the simulator. The oracle protocol is small and isolated
(one JSON object per line, `pcall`-wrapped, `@@ORACLE ` sentinel to skip PoB's stdout noise). Cache keys go stale on
their own (build file + oracle script + `vendor/pob` commit and diff + base args). `tools/sim/rules.py`, with a source
and a `data` / `player` / `assumed` status per rule, is the strongest part of the codebase. The docs are unusually
complete.

The weak spots are the seams between layers: the same knowledge is written down in more than one place, and the
copies have started to drift apart.

## Findings (most important first)

### 1. The rotations are defined twice, and `viper` already means two different things
- `tools/tree_value.py:31` `ROTATIONS['viper']` = `sim_boss.viper_spectral20(bs, keep_engulfed=True)` (Viper Stealth
  for 20 Spectral Impales, Blade of Night keeps the boss Engulfed).
- `tools/support_search.py:33` `rotation('viper')` = `sim_boss.viper_empowered_first(bs)`.
- ARCHITECTURE.md says tree, support and gear comparisons "share one measure". For `viper` they don't.
- Layering is inverted: the search layer imports its policies from question scripts (`sim_boss`, `sim_necrotic`),
  which is why `tree_value.py:140` has to hash those two script files into its cache key.
- Hidden ordering: `necro` needs `builds/variants/<Char>-necrotic.xml`, which only exists after `sim_necrotic.py` has
  run. Nothing checks for it.

**Suggestion:** move the policy functions and one `ROTATIONS` table into `tools/sim/rotations.py`. The question
scripts, `tree_value.py`, `tree_search.py` and `support_search.py` all import from there, and the tree-value cache key
hashes `tools/sim/` only. Make the `necro` rotation fail with a clear message (or build the variant) when the variant
file is missing.

### 2. Oracle and `Sim` setup are copy-pasted
- The base args `['@builds/scenarios/_progress.args', 'enemyIsBoss=None']` are hard-coded 8 times across the
  scripts (some via a local `ARGS`).
- `Sim(...)` is constructed in 8 places (`sim_boss.py:206`, `sim_impale_gens.py:34`, `sim_necrotic.py:123`,
  `sim_shades.py:62`, `sim_trash_clip.py:106`, `sim_viper.py:82`, `support_search.py:104`, `tree_value.py:76`) with
  slightly different defaults for `knives_hitting`, `immobilise_after`, `shard_cap` and `poison_limits`.
- This is how finding 1 happened, and the next drift will be just as quiet.

**Suggestion:** one `ARGS` constant and one `make_sim(build, oracle, **overrides)` in `tools/sim/` that reads
supports and the Jagged Edge shard cap from the build and applies the shared defaults.

### 3. Two scripts print wrong "Not modelled" lines
- `tools/sim_boss.py:228`: "Not modelled: Eye for Trouble (High Alert), Rage, Herald of Plague spread."
- `tools/sim_impale_gens.py:118`: "Not modelled: Grasp of Darkness (Blade of Night trigger), Rage."
- Eye for Trouble, Rage and Grasp of Darkness are all modelled (MECHANICS.md; `engine._init_rage`, `Sim.engulfed`,
  `Sim.high_alert`). Hard-coded caveats in scripts fall outside the "keep the docs current" rule.

**Suggestion:** delete both lines. `tools/sim/report.py` `footer()` already prints the real caveats from the build and
the rules. If a script needs an extra caveat, pass it through `footer(extra_assumptions=...)`.

### 4. Cache writes aren't atomic
- `tools/sim/oracle.py:100` and `tools/tree_value.py:171` write straight over the cache file
  (`json.dump(cache, open(path, 'w'))`).
- An interrupted 5-10 minute search can leave a truncated JSON file; every later run then crashes in `json.load`
  until someone deletes the file. Two runs on the same key also lose each other's entries (last writer wins; the docs
  already say to run searches one at a time).

**Suggestion:** write to `path + '.tmp'`, then `os.replace(tmp, path)`. Optionally treat an unreadable cache as empty
(with a warning) instead of crashing.

### 5. Oracle failures don't say why
- `tools/sim/oracle.py:57` starts PoB with `stderr=subprocess.DEVNULL`, so a Lua error surfaces only as
  `RuntimeError('oracle exited')`.

**Suggestion:** send stderr to a log file (`$CLAUDE_JOB_DIR/tmp` when set, else `builds/cache/oracle-<key>.log`) and
include its last lines in the exception.

### 6. The tree-value filter repeats the engine's Darkness patterns
- `tools/tree_value.py:111` decides "the simulator reads this line" with its own regex
  (`Maximum Darkness|maximum Darkness|count as consuming|Darkness when you enter Stealth`), a copy of the four Darkness
  patterns in `tools/sim/engine.py:273-276`. `Sim.BUILD_LINES` is shared properly; these are not.
- They match today. When a new Darkness line is added to the engine but not here, screening values that node at 0
  without any warning.

**Suggestion:** a `Sim.reads_line(line)` class method (Darkness patterns + `BUILD_LINES`) used by both the engine and
the filter, with the Darkness patterns moved into a table next to `BUILD_LINES`.

### 7. The `VALUE_VERSION` rule needs a manual step it doesn't need
- `tools/tree_value.py:134` must be bumped by hand after changing `tree_value.py` (CLAUDE.md rule), while
  `cache_path()` already hashes other source files.

**Suggestion:** hash `tree_value.py` itself in `cache_path()` (after finding 1, `rotations.py` is covered by hashing
`tools/sim/`), then drop `VALUE_VERSION` and the CLAUDE.md rule.

### 8. `Sim` is one 1,060-line class that depends on setup order
- The constructor queries PoB for Shroud (`engine.py:161`) before the rest of the state exists, which is why
  `hasattr(self, 'bl')` (`:583`), `hasattr(self, 'crit_log')` (`:240`), `hasattr(self, 'poisons')` (`:422`) and
  `getattr(self, 'poisons', ())` (`:589`) guards are needed.
- `self.extra_lines` is assigned twice (`:160` and `:176`).
- Poisons are positional 7-item lists read as `p[2]`, `p[3]`, `p[5]`.

**Suggestion:** no rewrite now. Initialise all state first and query PoB at the end of `__init__`, then drop the
guards; make a poison a small dataclass. Bleeding is item 1 on the ARCHITECTURE.md "Next" list: that's the natural
time to split the target's state (Impales, poisons, bleeds, Wither) into its own class.

### 9. There are no regression tests
- An engine change can shift every rotation's result, and nothing would notice except the player.

**Suggestion:** one golden-number test: run the four `ROTATIONS` on a frozen copy of the build (e.g.
`tests/fixtures/ShadyKith-lvl56.xml`) and compare the totals and breakdowns with stored values within a small
tolerance. With the oracle cache warm, it runs in seconds. A PoB change also shifts the numbers; the test then flags it,
and the stored values are re-recorded on purpose.

### 10. Repo hygiene and backups
- **Data-loss risk:** the local PoB patches (`LOCAL PATCH` commits on `local-integration`) exist only in
  `vendor/pob`'s local git history, and the main repo has no commits. Losing the disk loses them.
- `vendor/` (1.9 GB, a nested git repository), `builds/cache/` (25 MB, generated) and `builds/raw/` (raw API
  responses) aren't in `.gitignore`; a first `git add .` would pull them all in.

**Suggestion:** push `local-integration` to a personal fork, or `git -C vendor/pob format-patch` the `LOCAL PATCH`
commits into a `patches/` folder in this repo and note the upstream commit and PR list (MECHANICS.md already has the
list). Add `vendor/` and `builds/cache/` to `.gitignore`; decide whether `builds/raw/` should be versioned.

## Checked, no issues
- Token handling: `.secrets/` is git-ignored and mode 0700, `poe_oauth.json` 0600; the curl stand-in in
  `pob_import.lua` passes headers and POST bodies through `os.tmpname()` files (created 0600) and removes them.
- Client.txt: `sync_progress.py` only matches the area-generation, level-up and death lines (`RE_AREA`, `RE_LEVEL`,
  `RE_SLAIN`), as CLAUDE.md requires.
- Oracle cache invalidation: keyed by build content, `pob_oracle.lua`, `vendor/pob` HEAD + `git diff HEAD`, base args
  and `@file` contents; tree swaps add a tree key per query.

## Suggested order
1. Quick fixes, about 30 minutes in total: 3 (stale lines), 4 (atomic writes), 5 (oracle stderr), 7 (hash
   `tree_value.py`).
2. 1 and 2 together: one rotation registry and one `make_sim`. This fixes a real wrong result.
3. 9: the golden-number test, so the refactors below are safe.
4. 6 and 8: shared line reader, `Sim` init order and poison dataclass; split the target state when bleeding is added.
5. 10 soon, whenever convenient: it's the only data-loss risk, and it doesn't depend on the rest.
