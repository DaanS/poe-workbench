# PoE2 build workbench

Characters: ShadyKith (Shadow / Assassin); a Blood Mage Witch built around Exsanguinate is being planned (its simulator
runs on a planning build until the character is imported); see "Characters" below. New here (agent or human)? Start with `CLAUDE.md`. See `ARCHITECTURE.md`
for how it fits together and `MECHANICS.md` for what the model does and doesn't cover.

## Refresh the character (before any analysis)
```
bash tools/refresh.sh [Name]
```
Runs both steps below, then prints the level, allocated passives, skill gem levels and what changed since the last
refresh (`tools/build_summary.py`, against `builds/raw/<Char>-previous.xml`). The import's full output goes to
`builds/raw/<Char>-import.log`; on failure its last lines are shown and nothing else runs. The two steps:
```
bash tools/pob_headless.sh --import <Name>       # gear, tree, gems, level straight from GGG (PoB's own import code)
python3 -I tools/sync_progress.py <Name>         # quest rewards + enemy level from the game log
```
- `--import` writes `builds/<Name>.xml` and the raw API response `builds/raw/<Name>-<time>.json`.
  First run (or after the 7-day refresh token lapses) opens GGG's login in the Windows browser: authorize within 60 s.
  Tokens: `.secrets/poe_oauth.json` (mode 600). `--league-check` = self-test of HTTP + callback socket without logging in.
- `sync_progress.py` writes `builds/progress/<Name>.args` (quest rewards: area entered => taken; enemy level: last
  real area) and `builds/progress/<Name>.json`, reading the log from the profile's `league_start`. It warns when the
  build file is older than the character level in the log. `--from-pob-save` copies the newest Windows PoB save
  instead of using the direct import.
- Several characters in one game session: the log has no "playing as" line, so area entries are attributed using the
  named level-up / death lines around them, the characters' levels (an area more than 10 levels above a character
  isn't theirs) and, as a last resort, the closest level. `builds/progress/<Name>.json` counts guessed entries; the
  sync prints `CHECK` when a guess decides a quest reward or the enemy level.

## Characters
A character is known once it has a profile, `builds/profiles/<Name>.json` (the first `refresh.sh <Name>` creates
it). Every tool takes the character name as its first argument (`sim_trash_clip.py`: `--character`, default: the
recording's); without one it uses the only known character and refuses when there are several.
Profile fields (`tools/sim/character.py`): `league_start` (game log read from here), `attribute` ("+5 to any
Attribute" nodes valued as this; null = the class's highest starting attribute), `rules` (playstyle rules from
`rules.PLAYSTYLE`, e.g. `{"remnant_pickup_pct": 60}`; game rules can't be set per character), `pob_folder` (Windows
PoB folder for result builds).
Class-specific parts refuse other classes with a clear message: each shared rotation (its `cls`), the `sim_*.py`
scripts (Shadow; `sim_bloodmage.py`: Witch), `clip_hud.py` (the Shadow's HUD). `make_sim` picks the simulator by the
build's class (Shadow: `engine.Sim`, Witch: `witch.WitchSim`). PoB-level tools (`pob_headless.sh`,
`scan_unmodelled.py`, the oracle) and the tree data work for any class. The tree and support searches have only been
used with Shadow rotations; their line screening (`Sim.reads_line`) is the Shadow's.

## Rotation questions (simulator)
| Script | Question |
|---|---|
| `python3 -I tools/sim_shades.py` | Shadow Assault spam vs Shroud + Shadow Assault: time to 1/2/3 Shades, damage at 3/6/10/N s (boss and packs) |
| `python3 -I tools/sim_viper.py` | After a Viper Strike Ambush: spam the empowered attacks or re-stealth for Spectral Impales (boss and packs) |
| `python3 -I tools/sim_impale_gens.py` | Impale generators on a boss: per-use numbers, then 30 s fights with Viper Strike / Blade of Night as extractor, incl. the "Stealth for 20 Spectral Impales" loop |
| `python3 -I tools/sim_boss.py` | 30 s boss: the best Viper Strike rotations vs Blade of Night / Shadow Extraction loops and two guide rotations (knives -> Shadow Assault Ambush + Shadow Assault spam; Blade of Night Ambush + spam), each with and without Bloodstalker as a second Stealth skill |
| `python3 -I tools/sim_necrotic.py [--gem-level N]` | 30 s boss: Necrotic Poison: Viper Strike xN -> Viper's Bite / Cobra Lash loops vs the best Viper and Shadow Assault rotations, plus what-ifs with Necrosectomy, Instilled Venom and Lethal Venom. Adds Viper's Bite and Cobra Lash to a variant build (`builds/variants/<Char>-necrotic.xml`, regenerated every run) |
| `python3 -I tools/sim_bloodmage.py [Name] [--build XML --enemy-level N] [--payoff SKILL]... [--spikes N] [--enemy-life N\|normal] [--normal] [--fill PCT]` | Witch / Blood Mage, 60 s boss: Exsanguinate only; per payoff skill (every damaging skill without Corrupted Blood: Bone Cage, Bonestorm channelled to `--spikes`...) the payoff alone and Exsanguinate until its Corrupted Blood covers a whole payoff use then the payoff; each also + Blood Reservoir (at `--fill`% full, default 100, or before the fight ends). Columns: hit damage, Corrupted Blood extra damage, Blood Expulsion, Life spent / leeched / from remnants, unpaid uses, lowest Life, share of the fight on Full Life, seconds the target was Pinned (`--normal`: a normal monster's Pin threshold). Without a Witch character: `--build tests/fixtures/BloodMage-lvl40.xml --enemy-level 40` |
| `python3 -I tools/sim_trash_clip.py <scenario.json> [--kills N] [--grim-level N] [--list]` | Trash as actually played, from a recording: replays the recorded Ambushes (times, Shroud or Bloodstalker), calibrated per Ambush to the HUD's Darkness, then compares Blade of Night without Impale, Grim Bargain and Oath of the Brotherhood by the damage of each Ambush to its target. Default scenario: `builds/scenarios/trash-clip-20261218.json` |

Recordings (1920x1080, needs `ffmpeg`; H.264 or AV1):
- `python3 -I tools/clip_hud.py <video.mp4> builds/scenarios/trash-<name>.json [--start S] [--end S] [--max-darkness N]`
  reads the Darkness/Rage bar, Stealth and which skill entered it, 10 times per second. A few minutes of normal play
  are enough; HUD positions and the R/F key binds are in the script. `--max-darkness`: the bar's full width, once
  maximum Darkness is above 30.
- `python3 -I tools/clip_gains.py A.json [B.json ...]`: where the Darkness came from (Conceal, right after an Ambush,
  other), per Ambush and per minute. Compare recordings that differ in one thing (A/B).
- To look at frames yourself: `ffmpeg -ss <s> -i <video> -frames:v 1 out.png` (skill bar bottom right, Darkness /
  Rage bar above it: teal = Darkness, red = Rage; Ambush skills get a border in Stealth, Ethereal Knives turns purple).
Result 2026-12-18 (level 55, first clip): Grim Bargain +14% per trash Ambush, but it needs Jagged Edge's Spirit;
swapped for Jagged Edge it is +2% in trash and -16% / -27% on bosses (Viper's Bite loop / Shadow Assault).
A/B recordings 2026-12-18 (level 56): the Impale support on Blade of Night adds 0-4 Darkness per Ambush (19.4 vs 15.6
at Ambush; part of it may be the slower pace of the Impale recording), i.e. at most about +6% Ambush damage; remnants
give about 9 Darkness per Ambush, Conceal about 5.

Common options: `[Name]` (the character; see "Characters"), `--seconds N`, `--rule name=value` (override any rule in
`tools/sim/rules.py` for one run). Script-specific: `--log TEXT` (event log of matching rotations; `sim_boss.py --log-actions 0` = whole fight), `--kill-interval S`, `--knives N`, `--swap S`, `--immobilise-after S`.
Every run ends with what the class's mechanics read from the build (Shadow: Darkness, and any Darkness line it doesn't
model; Witch: Life, Corrupted Blood and Blood Reservoir totals), then the assumed (unconfirmed) rules its numbers
depend on. A rotation that needs a skill the build doesn't have (a gem you removed) is skipped and listed under
"Skipped"; the rest still run. The searches (`tree_search.py`, `tree_value.py`, `support_search.py`) instead stop
before starting when the chosen rotation needs a missing skill.
`--rule ambush_consumes_all_darkness=false` shows results without Darkness, `--rule rage_max=0` without Rage,
`--rule high_alert_on_entering_stealth=false` without Eye for Trouble.

Estimates that should be measured in-game some time: `IN_GAME_TESTS.md`.

## Support gem questions
`python3 -I tools/support_search.py [Name] --skills "Viper Strike,Viper's Bite" --rotation necro|viper|bon|sa [--max-tier 3]`
ranks support gems for the given skills by a rotation: a whole 30 s boss rotation (`necro`: the Viper's Bite loop;
`sa`: the Shadow Assault boss rotation) or, with `bon`, the trash loop Shroud -> Blade of Night Ambush that kills,
measured as the damage one target takes per Ambush. Candidates:
tier 1..max-tier, no lineage gems, only those PoB applies to the skill; socket counts from the last import; one
support per category per skill. Steps: each support alone, every combination of the best `--top` 8 per skill, then
the best `--joint` 3 of each skill together. Supports that give the skill a cooldown (Hourglass, Expanse) are left out:
the rotations don't wait for cooldowns on those skills. Supports that add poison stacks (Escalating Poison) raise the
skill's poison limit in the simulator. Supports with a resource cost the simulator doesn't track (Ambrosia: Mana Flask
charges per use) count as if always paid: check those yourself. About 5 minutes.

## Passive tree questions
| Script | Question |
|---|---|
| `python3 -I tools/tree_search.py --rotation sa\|viper\|bon[,...] --add N` | Which N points to add to the current tree for these rotations |
| `python3 -I tools/tree_search.py --rotation sa,bon --respec N` | The best N-point tree from scratch (ascendancy kept), and what it refunds |
| `python3 -I tools/tree_value.py [--rotation sa\|viper] [--depth 8]` | Value of every notable within reach of the current tree (alone and with its path), per point |

Rotations (`tools/sim/rotations.py` ROTATIONS, shared by every search and `tests/golden.py`; each has a class and a
fight length). Witch (60 s boss, the payoff skill = the build's first damaging skill that doesn't inflict Corrupted
Blood): `bm_exsang` = Exsanguinate only; `bm_payoff` = Exsanguinate until Corrupted Blood covers a payoff hit, then
the payoff; `bm_reservoir` = `bm_payoff` + Blood Reservoir when full or before the fight ends. Shadow: `necro` = 30 s boss, Viper Strike x4 -> Viper's Bite, + Bloodstalker (needs
Viper's Bite: the tools then run on `builds/variants/<Char>-necrotic.xml`, written automatically from the build with
the same tree). `sa` = 30 s boss, knives to 20 -> Shadow Assault Ambush, spam Shadow
Assault, Crescendo repeat first, + Bloodstalker; `viper` = 30 s boss, Viper Stealth for 20 Spectral Impales, Blade of
Night keeps the boss Engulfed, + Bloodstalker; `bon` = trash: Shroud -> Blade of Night Ambush that kills (a Shroud use
comes back), next Ambush on a fresh enemy; measured as the damage one target takes (Shroud's hit + the Ambush and its
Shade echoes; one-shot potential). Several rotations: the search maximises the weighted sum of % gains
(`--weights`, default equal).
`tree_search.py` options: `--rounds 3` (re-value around the result and search again), `--starts 6` (different first
picks), `--exclude REGEX` (never allocate nodes with a matching line, e.g. `--exclude Shade` to see an Impale tree),
`--keystones` (allowed; excluded by default: PoB can't weigh e.g. Chaos Inoculation's 1 Life),
`--keep "Name,Name"` (with `--respec`: notables that must stay, e.g. mana or defence nodes the rotations can't value;
they and the shortest paths to them count against the budget, and the search can't refund them),
`--depth D`, `--workers W` (parallel PoB processes; default cores - 4). The first run for a tree takes a few minutes
(node values are cached in `builds/cache/treevalue-*.json`); output: the best trees by exact simulation, notables,
small nodes, defence changes vs the current tree, refunded notables (respec), conditional lines to check.
"+5 to any Attribute" nodes are taken as Dexterity.
Speed and cooldown nodes (skill/attack speed, cooldown recovery) get lumpy values: the rotations are deterministic, so
a small speed change can tip a whole fight (a Shade renewed before it expires, Shroud ready when a combo ends). E.g.
on Shadow Assault 5% skill speed = +1.0% but 10% = +8.6%. Read single numbers for such nodes as rough.

## Headless Path of Building
- `vendor/pob`: PathOfBuilding-PoE2 on branch `local-integration` (dev + merged open PRs + local patches, see
  MECHANICS.md). Don't `git pull` it blindly. `vendor/luajit`: LuaJIT built from source. Both are git-ignored; the PRs
  and local patches are saved in `patches/pob/series/` (see MECHANICS.md "Workflow"). Each checkout (git worktrees
  too) has its own `vendor/pob`: `tools/pob_sync.sh` builds it from `patches/pob/` (BASE from GitHub + the series,
  about a minute) and rebuilds it when `patches/pob/` changes; `pob_headless.sh` and the oracle run it first.
- `bash tools/pob_patch.sh "<what it fixes>"`: after editing `vendor/pob` (e.g. `src/Modules/ModParser.lua`),
  regenerates ModCache, commits `LOCAL PATCH: <what>` + the ModCache commit, exports `patches/pob/`.
- Fresh setup on a new machine (WSL2 Ubuntu):
  ```
  sudo apt install -y build-essential git ffmpeg lua-socket lua-sec      # lua-socket/lua-sec: character import
  git clone https://github.com/LuaJIT/LuaJIT.git vendor/luajit && git -C vendor/luajit checkout b82d612fe6d4 && make -C vendor/luajit
  bash tools/pob_sync.sh                                                  # vendor/pob from patches/pob
  ```
  Then put the OAuth token file in `.secrets/` (or let the first `refresh.sh` log in) and run `bash tools/refresh.sh`.
- `bash tools/pob_headless.sh builds/X.xml [@args-file ...] [configVar=value ...] [flags]` — loads the build and prints
  defences + per-skill DPS (`tools/pob_run.lua`). `@file` = one argument per line, `#` comments allowed.
  PoB2 defaults the enemy to a level-82 pinnacle boss: pass `@builds/progress/<Name>.args enemyIsBoss=None` for campaign numbers.
  Flags: `--coverage` (tree/item/gem lines PoB ignores), `--skills` (active skills + reservation),
  `--main=Skill --mods=A,B` (modifiers on a skill), `--main=Skill --outputs=A,B` (PoB output fields, e.g.
  `PoisonStackPotential,ManaCost`; printed as `output<TAB>name<TAB>value` lines before the DPS table), `--parse="mod line"`, `--parse-file=path` (one line per row: ok / partial / none),
  `--quest-stats="line|line"` (test PoB's
  quest-reward matching), `--regenerate-mod-cache` (after any parser change; otherwise PoB serves stale parses).
- `bash tools/pob_headless.sh --oracle builds/X.xml [@args ...]` — persistent PoB answering JSON queries
  (`tools/pob_oracle.lua`); driven by `tools/sim/oracle.py`, answers cached in `builds/cache/` (a change to the oracle
  script or to `vendor/pob` starts a new cache). `info` = skills with support stats + every tree/item text line;
  `tree` = use another passive tree in place (`Oracle.set_tree(ids)`; about 0.04 s). One lookup = PoB's calculation
  for the queried skill only (about 0.01 s); `ORACLE_BUILD_OUTPUT=1` uses PoB's buildOutput (all skills, Full DPS,
  effective health) and `FULL_REBUILD=1` the GUI rebuild instead (same numbers, for checking).
  Skills by name, or `id:<grantedEffect id>` when two share a name (e.g. `id:ShrapnelTrapPlayer`).
- `tools/shim/lua-utf8.lua`: ASCII stand-in for PoB's lua-utf8 DLL.
- Scenario files for single runs: `builds/scenarios/campaign-sustained.args`, `campaign-opener.args` (combine with `builds/progress/<Name>.args`).

## Other tools
- `tools/stat_text.py` — game text for stat ids: `python3 -I tools/stat_text.py vendor/pob/src/Data/StatDescriptions <stat_id> ...`
- `tools/tree_nodes.py` — passive node names/stats for a class (switchable nodes differ per class):
  `python3 -I tools/tree_nodes.py vendor/pob/src/TreeData/1_0/tree.lua <Class> <node ids> [frontier]`
- `tools/decode_pob.py` — PoB export code → XML.
- `tools/write_tree_build.py <build.xml> <node ids> <out.xml> [--character Name]` — copy of a build with another passive tree (e.g. the
  ids `tree_search.py` prints last), to open in PoB; new attribute nodes become Dexterity, dropped jewel sockets lose
  their jewel.
- `tools/variant_build.py <build.xml> <out.xml> --add-skill "Gem:level:Support,Support" [--after "Skill"]` — copy of a
  build with extra skill gems (in groups after that skill's, same weapon set; default: after the first group), to ask
  PoB about skills you don't use yet. Skills the build
  already has are skipped, so PoB answers for your own gem and supports.
- `tools/build_summary.py <build.xml> [older.xml]` — level, passives, skill gem levels, and changes against an older copy.
- `tools/scan_unmodelled.py` — notables/keystones near the class start (+ ascendancy) whose mechanic-related lines
  neither PoB nor the simulator models: `python3 -I tools/scan_unmodelled.py [Name] [--depth 25] [--all]` (class and
  ascendancy from the build; its keyword filter is the Shadow's mechanics, so use `--all` for other classes).

## Ad-hoc comparisons (gear, a single support, any one-off)
No script for these: write a variant build and measure it with the same rotations the searches use.
1. Copy `builds/<Name>.xml` to `$CLAUDE_JOB_DIR/tmp/` and edit it: an item is an `<Item id="N">` block in PoB's
   text format (base name, `Implicits: N`, one mod per line; `{crafted}` / `{fractured}` prefixes allowed) plus its
   `<Slot itemId="N" name="Weapon 2"/>` in the `<ItemSet>`; a support is a `<Gem>` line in the skill's group
   (`gemId`, `skillId`, `variantId`, `nameSpec` from `vendor/pob/src/Data/Gems.lua`);
   `support_search.set_supports(xml_text, skill, [names])` rewrites a skill's supports for you.
2. Measure, from the repo root:
   ```python
   import sys; sys.path.insert(0, 'tools')
   from sim import rotations as R
   path = 'path/to/variant.xml'
   o = R.oracle(path, '<Name>', persist=False)   # the character whose progress (enemy level, rewards) applies
   try:
       print(R.measure('bon', R.run('bon', o, path)))  # rotations: sa, viper, bon, necro (R.ROTATIONS)
   finally:
       o.close()
   ```
   A Witch variant: `R.run('bm_reservoir', o, path)`; a planning build without a character:
   `R.oracle(path, None, ['enemyIsBoss=None', 'enemyLevel=40'])`.
   Single hits: `o = R.oracle(path, '<Name>', persist=False)`, then
   `o.query('Blade of Night', None, conditionAmbushing=True, conditionInStealth=True)` (keys: `OUT_KEYS` in
   `tools/pob_oracle.lua`, plus `levelStats` = the stat set's gem stats at its level, `enemyLevel`, `monsterLife`;
   close it with `o.close()`).
3. Check PoB reads every new line (`pob_headless.sh <variant> --coverage`) and the attribute requirements (`Str`,
   `Dex`, `Int` outputs).
Example (2026-12-19): a Parrying Dagger with 48-136 physical replacing the off-hand Obsidian Dagger: Blade of Night
trash Ambush +27%; replacing the main-hand Engraved Knife (lucky Ambush damage): +22%, but +29% vs +23% on the Shadow
Assault boss rotation. Pure Brutality vs Brutality II on Blade of Night: -8% per hit (it deletes the added fire).

## Files
- `tests/golden.py`: regression test, every shared rotation on the frozen builds in `tests/fixtures/` (Shadow:
  ShadyKith level 57, 2026-12-19; Witch: `BloodMage-lvl40.xml`, a planning Blood Mage with Blood Barbs, Vitality Siphon
  and Sanguine Tides, Bone Cage as the payoff, no gear) against `tests/golden.json`. Run it after any simulator, rule, rotation or PoB change; `--record` to
  accept an intended change. `tests/multichar.py`: a temporary second character (a level-20 Witch,
  `tests/fixtures/SmokeWitch-lvl20.xml`) next to ShadyKith: name resolution, progress args, profile rules, tree
  tools per class, class guards, game-log attribution; it removes the character again.
- `patches/pob/`: the PoB PRs and local patches as a patch series (`tools/pob_patch.sh` /
  `tools/pob_export_patches.sh` write it, `tools/pob_sync.sh` / `tools/pob_rebuild.sh` apply it); `BASE` = the upstream
  commit it applies to. Exporting again gives the same files (stable messages, dates, no "n/m").
- Per character `<Name>`: `builds/<Name>.xml` (current build, rewritten by every refresh), `builds/profiles/<Name>.json`
  (hand-edited, see "Characters"), `builds/progress/<Name>.args` + `.json` (generated by the sync),
  `builds/raw/<Name>-*` (raw API responses, import log, `<Name>-previous.xml` for the change summary; git-ignored),
  `builds/results/<Name>/` (saved search outputs, `<what>-<rotation>-lvl<level>.txt`, node ids on the last line),
  `builds/variants/<Name>-<what>.xml` (search winners to open in PoB, `<Name>-necrotic.xml`, one-offs).
- `builds/scenarios/`: PoB args files for single runs and recordings read by `clip_hud.py` (`trash-*.json`,
  `tests-*.json`; each names its character).
- `builds/cache/`: generated, keyed by content (git-ignored). `builds/archive/`: old builds from before the direct
  import (level 22 snapshots, a level-33 respec winner).
