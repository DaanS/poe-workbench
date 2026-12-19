# PoE2 build workbench: start here

This repo answers gameplay questions for the player's Path of Exile 2 (1.0) characters: rotations, supports, passive
tree choices and gear swaps. It uses a headless Path of Building (PoB) for single hits and a Python simulator for
everything over time.

Characters (`builds/profiles/<Name>.json` = known): **ShadyKith** (Shadow / Assassin), the one everything so far is
about. The simulator's mechanics, rotations and recordings reader are Shadow-only; for another class only PoB-level
questions work until its mechanics are added (ARCHITECTURE.md "Characters").

## Read first
| File | What's in it |
|---|---|
| `README.md` | Every command: refresh, rotation scripts, support / tree searches, recordings, PoB tools, file layout, ad-hoc comparisons |
| `ARCHITECTURE.md` | Design (oracle, simulator, rules, tree optimiser), where inputs come from, status and next steps |
| `MECHANICS.md` | What PoB and the simulator model and don't, the local PoB patches and how to rebuild them |
| `tools/sim/rules.py` | Every game rule the simulator uses, with its source and status: `data`, `player` (confirmed) or `assumed`; playstyle rules can be set per character |
| `IN_GAME_TESTS.md` | Estimates the player may measure in-game some time (per character); add new estimates here |
| `tools/sim/character.py` | Characters: profiles, per-character files, class and attribute choice, name resolution |

## First step of every session
```
bash tools/refresh.sh <Name>
```
Imports the character from GGG, syncs quest rewards and enemy level from the game log, and prints what changed
(level, passives, gems). Check whether a change affects the question at hand before analysing. A new name adds a
character (creates its profile). Every tool takes the character name; without one it uses the only known
character and refuses when there are several, so always name it once there are two. If the sync prints `CHECK`
(area entries attributed by guess, when several characters were played in one game session), tell the player.

## Setup (already done on this machine)
- WSL2 Ubuntu. Python 3 standard library only; run scripts with `python3 -I`.
- `vendor/luajit`: LuaJIT built from source. `vendor/pob`: PathOfBuilding-PoE2, branch `local-integration`
  (upstream + open PRs + local patches, see MECHANICS.md). Never `git pull` it. Both are git-ignored; README.md
  "Fresh setup" rebuilds them (`tools/pob_rebuild.sh` replays `patches/pob/`).
- `ffmpeg` (apt) for reading gameplay recordings.
- OAuth tokens: `.secrets/poe_oauth.json` (git-ignored, mode 600).

## Hard rules
- Privacy: never read `Settings.xml` in the Windows PoB folder (it may hold tokens). From the game log
  (`Client.txt`) read only area-generation, level-up and death lines; it also contains chat. Never print or send the
  tokens. No file watchers: read logs and recordings only when asked (GGG's developer rules).
- Don't commit unless asked. The repo is pushed to a private GitHub repo (`origin`); `vendor/pob` uses local commits
  (MECHANICS.md workflow).
- Don't overwrite the player's PoB builds. To show a result in PoB, copy a new file into
  `/mnt/c/Users/daans/Documents/Path of Building (PoE2)/Builds/<the profile's pob_folder>/` (ShadyKith: `1.0 BABY!`;
  none set: ask) under a new name and check it doesn't exist.
- 1.0 is newer than any model's training data. Check mechanics in PoB's data (`vendor/pob/src/Data`) or ask the
  player, not from memory. A rule you couldn't confirm goes into `rules.py` as `assumed`, and the scripts print it.

## Player preferences (they shape every answer)
- Don't ask the player to type progress or in-game numbers; read them (refresh, game log, recordings).
- Model mechanics correctly first, optimise after. Compare rotations over time, not single-skill DPS.
- A hit that can inflict Impale never extracts one (devs' rule, player-confirmed).
- Conditions on your own life (Full / Low Life) and keystones like Chaos Inoculation count as 0 by default; show them
  as a separate "if you build for it" option.
- Mana isn't modelled, on purpose. Results assume costs are paid. A one-line cost note is fine when a suggestion
  raises a cost a lot; don't propose a mana model.
- Every upgrade suggestion needs a concrete way to get it with campaign-level resources (drops are scarce).
- Low-odds chance effects (e.g. 20% double projectiles) are counted at expected value but shown separately.

## Working conventions
- Temporary files go in `$CLAUDE_JOB_DIR/tmp` when set, not in `/tmp` or the repo.
- Run searches (`tree_search.py`, `support_search.py`, long `sim_*` runs) one at a time: each already uses most
  cores. They take about 5-10 minutes; run them in the background.
- PoB answers and node values are cached in `builds/cache/`, keyed by build file, oracle script and `vendor/pob`
  commit (node values also by the code in `tools/sim/` and `tree_value.py`), so they go stale on their own.
- One rotation table and one simulator setup: `tools/sim/rotations.py` (`ROTATIONS`, `make_sim`, `ARGS`); policies
  live in `tools/sim/policies.py`. New scripts use these instead of constructing `Sim` / `Oracle` args themselves.
- After changing the simulator, a rule, a rotation or PoB: `python3 -I tests/golden.py` (seconds with a warm cache).
  A difference you intended: re-record with `--record` and tell the player which numbers moved and why.
- After a new `LOCAL PATCH` or PR merge in `vendor/pob`: `bash tools/pob_export_patches.sh` (`vendor/` is
  git-ignored; `patches/pob/` is the backup, MECHANICS.md "Workflow").
- Keep the docs current: when something changes, revise the stale part of README / ARCHITECTURE / MECHANICS / rules.py,
  don't just append. Date status lines (YYYY-MM-DD).
- Per character: results the player may want later go in `builds/results/<Name>/`, build variants in
  `builds/variants/<Name>-<what>.xml`, recordings carry a `character` field. Playstyle estimates (rules in
  `rules.PLAYSTYLE`) go in that character's profile, not in `rules.py`; game rules stay shared.
- After touching character handling, progress sync or the tree tools: `python3 -I tests/multichar.py` (a temporary
  second character of another class; about a minute).
