# Architecture (updated 2026-12-19)

Goal: answer gameplay questions (rotations, combos, generator choices, supports, passive tree, gear) for the current
character without typing progress or in-game numbers into the chat.

## 1. Three layers

```
 inputs (on demand)               damage oracle (PoB)              rotation simulator (Python)
 ──────────────────               ───────────────────              ───────────────────────────
 GGG API via PoB import ──┐       one long-running PoB process     timeline of actions + state:
 Client.txt (areas)     ──┼──►    loads the build once, answers ◄─► Stealth/Ambush, cooldown uses,
 recordings (HUD)       ──┤       "skill X in state S" queries,    Shades, combos, Impales on the
 (screenshots: planned) ──┘       cached per build version         target, shards, poisons, empowers
                                                                          ▲
                                  searches on top: support_search.py, tree_value.py / tree_search.py
```

**Damage oracle** (`tools/pob_oracle.lua`, client `tools/sim/oracle.py`). `info` returns the skills with their supports'
stats and every allocated tree / equipped item line, so the simulator can read mechanics PoB doesn't model (Darkness)
from the build. Query: `{skill, statSet, config}` where
`config` is a set of PoB config overrides for this query (ambushing, shards, Weak Points, impale uptime...). Answer:
PoB's outputs incl. per-hand `AverageDamage`, `CastRate` (use rate before any cooldown cap), cooldown/uses, poison
DPS/duration, stored damage per Impale for an Impale source, gem level, stat-set base multipliers, skill types.
`tree` swaps the passive tree in place (same class / ascendancy / attribute choices; new "+5 to any Attribute"
nodes become Dexterity); a lookup runs PoB's initEnv + perform for the queried skill only (no GUI rebuild, no Full
DPS / all-skills cost pass / effective health; checked identical on every lookup of the boss rotations).
Also per query: Life costs, leech per hit and its duration, Life regeneration, the queried stat set's gem stats at
its level (`levelStats`: Corrupted Blood %, Blood Reservoir capacity, Life per remnant...), the enemy level and PoB's
base Life of a normal monster of that level.
Derived: damage per use = TotalDPS / Speed; time per use = 1 / CastRate. Cache: `builds/cache/oracle-<hash>.json`,
keyed by build file + oracle script + `vendor/pob` content (tree) + base args + query. PoB stays the single source of truth for scaling.

**Simulator** (`tools/sim/`). `core.SimCore` is the shared part: the clock, the event log, PoB lookups with
part-time conditions blended (Critical Hit Recently, Full Life), the run loop and damage totals. Each class adds its
mechanics in a subclass; `rotations.make_sim` picks it by the build's class.

**Witch / Blood Mage** (`tools/sim/witch.py`, 2026-12-19): Exsanguinate (PoB's hit; one tendril on a single target),
Corrupted Blood on the target as a pool (a hit adds its gem's % of the damage, capped at half the target's Life; other
damage removes as much and the target loses it again; hits that inflict it don't remove it), Life as far as Blood
Reservoir needs it (costs incl. Sanguimancy's, PoB's leech per hit over its duration into missing Life, regeneration,
Life Remnants every 3 s on hit at a pickup rate, overflow; no damage taken), Blood Reservoir (stores leech-recovered
and remnant Life up to the gem's maximum) and Blood Expulsion (damage per second = stored blood for 4-8 s, removes
Corrupted Blood), and a generic `cast(skill)` for any other skill. Mana stays unmodelled.

**Shadow** (`tools/sim/engine.py`, `Sim`). Owns everything PoB can't express as one hit:
- timing, Shroud uses (Second Wind) and resets on kill (only when empty and not in Stealth), Shrapnel Trap uses,
  weapon-set swaps;
- Stealth and Ambush (only the hit that breaks Stealth), Darkness (gained on entering Stealth, consumed by an Ambush for
  more damage; a multiplier on top of PoB's numbers), Shades (base 6 s, limit 3, plus the build's Shade limit /
  duration lines; the current build has 4), Shadow Assault combo, Ambush skipping
  to the Final Strike, Crescendo's repeat, Final Strike = player hit + new Shade's dash + repeat dashes;
- Shade echoes of melee Ambushes (whole attack incl. triggered hits, 50% less);
- the target: Impales (strongest extracted per non-impaling hit, max 20, Spectral = full + 60% area), poisons over
  time with per-skill stack limits; Jagged Edge shards (one per extraction, independent 8 s timers); Weak Points timers;
- Viper Strike empower (next 3 melee attacks trigger Virulent Burst);
- Engulfed in Darkness on the target (Blade of Night), its explosion on kill / Immobilise / consume, remnant and
  Impale Darkness; Shadow Extraction + Backstab Shade; Bloodstalker (second Stealth skill, Prey, Death's Dagger).
Each damage number is an oracle query for the state at that moment. Hits use PoB's crit-averaged damage: the
simulator gives expected values, not per-hit spread (a one-off Monte Carlo of crit rolls per Ambush was done
2026-12-19 for a crit-heavy tree; not a tool).

**Rules** (`tools/sim/rules.py`): every mechanic rule with its source and status — `data` (gem stats / game constants
in vendor/pob), `player` (confirmed by the player), `assumed`. Scripts print the assumed rules their results depend
on; `--rule name=value` overrides one for a run.

**Tree optimiser** (`tools/tree_value.py`, `tools/tree_search.py`):
- screening: each distinct node stat set is added to a reference tree as extra lines (PoB custom modifiers, which
  PoB skips when only partly parsed, like tree lines; plus the simulator's own line reader) and the rotation is
  re-simulated (parallel PoB processes). A filter first replays the rotation's lookups per skill (plainest and most
  stateful config); unchanged outputs and no simulator-read line = no damage value. Checked equal to a real tree swap.
- search: budgeted connected subtree maximising summed node values: greedy by value per point along
  max-value shortest paths, then drop-a-branch-and-regrow until nothing improves, from several first picks.
- rounds: re-value around the result (nodes in it get the value of a second copy) and search again;
- exact: final trees simulated with real tree swaps.

**Rotations** are policy functions (`tools/sim/policies.py`): "if Shroud ready and not in Stealth: Shroud; elif ...".
The question scripts (`tools/sim_*.py`) combine them into their own lists. Output: damage over time windows, breakdown
(hits / Impale / poison / area), time-to-condition, and an event log (`--log`) to check against how it plays.
`tools/sim/rotations.py` holds the fixed set the searches use (`ROTATIONS`: `sa`, `viper`, `bon`, `necro`) and the one
simulator setup (`make_sim`: the build's supports and Jagged Edge cap, the poison limit, 7 knives, boss Immobilised
once after 10 s; scripts override what they vary), so tree, support and gear comparisons share one measure.
`tests/golden.py` runs those rotations on a frozen build and fails when any number moves.

**Support search** (`tools/support_search.py`): each candidate support alone, then combinations of the best per
skill, then the best of several skills together, each by a full rotation run with the gem swapped in the build.

**Recordings** (`tools/clip_hud.py`, `clip_gains.py`, `sim_trash_clip.py`): the HUD's Darkness bar, Stealth and
Stealth skill are read from fixed pixel positions; the replay calibrates per-Ambush pack size to the recorded Darkness.

**Characters** (`tools/sim/character.py`, 2026-12-19). Shared: PoB and its patches, the oracle, the content-keyed
caches, the simulator core, game rules, the search algorithms. Per character: build, profile (league start, attribute
choice for "+5 to any Attribute" nodes, playstyle rules, PoB folder), progress args from the game log, raw imports,
results, variants, recordings. Tools take the character name and resolve it (`character.resolve`: the only known
character, else refuse); variant and temporary builds carry the character explicitly to the oracle (`R.oracle(build,
character)`), never derived from a file name. Class from the build (`<Build className>`), not hard-coded.
Class-specific: the simulator subclasses (Shadow `engine.Sim`, Witch `witch.WitchSim`), the shared rotations
(`Rotation.cls`), the `sim_*.py` scripts and the recordings reader (Shadow's HUD). A class gets: its mechanics as a
`SimCore` subclass, rules with sources, policies and rotations with their `cls`, a golden fixture, and a HUD profile if
it gets recorded. The Witch has all but the HUD, on a planning build (`tests/fixtures/BloodMage-lvl40.xml`) until the
character is imported. `tests/multichar.py` checks the separation with a temporary Witch.
Skills the build doesn't have: the oracle raises `MissingSkill` (no hand-kept list of which rotation needs what);
question scripts skip and list those rotations (`report.skipped`), searches stop up front (`rotations.check_skills`).

## 2. Inputs without typing

| What | Source | How |
|---|---|---|
| Gear, tree, gems, level | GGG character API through PoB's own import code, headless (`tools/pob_import.lua`; PoB's client id, approved by the player 2026-12-14) | `bash tools/pob_headless.sh --import <Name>`. Fallback: `sync_progress.py --from-pob-save` (newest Windows PoB save whose `lastCharacterHash` = sha1(name)) |
| Quest rewards | Campaign progress from Client.txt: a reward counts as taken once the character entered its area. Area entries are attributed per game session (client PID) from the named level-up / death lines around them: the same character on both sides = theirs; otherwise the characters named nearby (or in the session), minus those more than 10 levels below the area, then the closest level ("guess", counted and flagged). | `python3 -I tools/sync_progress.py <Name>` → `builds/progress/<Name>.args`. Choice rewards keep PoB's default and are reported. |
| Area / enemy level | Client.txt `Generating level N area "X"` lines (the log also has chat; only these lines and level-up/death lines are read) | same script |
| How the player actually plays trash | A screen recording (the player records it); `tools/clip_hud.py` reads the Darkness/Rage bar, Stealth and the Stealth skill used from the HUD | scenario file for `tools/sim_trash_clip.py` (built 2026-12-18) |
| In-game numbers to validate PoB | Steam's per-game screenshot folder (F12 in game) | **planned, not built** |
| Gear to compare | The player pastes the item (in-game Ctrl+Alt+C text) | added to a variant build by hand (README, ad-hoc comparisons) |

Why quest rewards don't come from PoB/GGG: verified from the raw API response that `passives.quest_stats` only holds
"Broken Boss Faces"; no Spirit/resistance/life rewards anywhere. PoB then unticks every reward. 1.0 also no longer logs
stat rewards in Client.txt.

Ruled out for character data: poe.ninja (blocks scripts; character API internal), GGG's legacy public endpoints (403),
a GGG OAuth app of our own (registration closed). GGG's developer rules: read log/screen data only on demand while
the player is aware: no file watchers.

## 3. Status (2026-12-20)
Done:
- Inputs: direct import + refresh script, progress sync, recordings of trash play (2026-12-18).
- Oracle + cache (atomic writes; PoB's error output shown when it dies), simulator core, rules with status.
- One rotation table + simulator setup (`sim/rotations.py`), regression test (`tests/golden.py`), PoB patches backed
  Multi-character support: profiles, per-character progress / results / variants / recordings, class from the build,
  per-character playstyle rules, game-log attribution for several characters per session, class guards,
  `tests/multichar.py` (2026-12-19).
  up as a replayable series (`patches/pob/`) (2026-12-19, from the architecture review).
- Mechanics: Darkness, Rage (shared bar), Impales / Spectral / shards / Weak Points, poisons and Necrotic Poison
  (Viper's Bite, Cobra Lash, Lethal Venom, Necrosectomy, Instilled Venom), Shade echoes and dashes, Viper Strike
  empower, Blade of Night + Grasp of Darkness (packs: Impale Darkness from several Engulfed enemies, remnants),
  Shadow Extraction / Backstab, Bloodstalker / Death's Dagger, Eye for Trouble / High Alert, Whirling Blades,
  Shrapnel Trap (swap weapon), Grim Bargain's regeneration, the tree lines in MECHANICS.md.
- Questions: rotation scripts (`sim_shades`, `sim_viper`, `sim_impale_gens`, `sim_boss`, `sim_necrotic`,
  `sim_trash_clip`), support search (2026-12-16), passive tree add-N / respec search with `--keep` (2026-12-15..19).
- Witch / Blood Mage (2026-12-19, planning build, no character yet): shared `SimCore`, `WitchSim` (Exsanguinate,
  Corrupted Blood, Life for Blood Reservoir, Life Remnants, Blood Reservoir / Expulsion, any skill as payoff),
  `sim_bloodmage.py`, rotations `bm_exsang` / `bm_payoff` / `bm_reservoir`, golden fixture. Same day: Full / Low
  Life from the tracked Life, Pin buildup (PoB's per hit, boss threshold) with Pinned lookups, remnant and "cast speed
  per different spell" tree lines; local PoB patch: "Spells that cost Life" counts percentage costs (Exsanguinate).
  2026-12-20: Bonestorm channelled and released by the simulator (`WitchSim.channel`, rotation `bm_bonestorm`);
  `sim_bloodmage.py` compares every payoff skill.
- PoB per checkout (2026-12-19): each checkout / worktree builds its own `vendor/pob` from `patches/pob/`
  (`pob_sync.sh`, automatic) and records patches with `pob_patch.sh`, so background jobs in worktrees can patch PoB.
- Deliberately not modelled: mana (player, 2026-12-18); Life only as far as Blood Reservoir needs it (player,
  2026-12-19). Estimates to measure: `IN_GAME_TESTS.md`.

Decisions that constrain the tree optimiser:
- Conditional lines on your own life (Full / Low Life) and keystones count as 0 by default (player, 2026-12-15),
  except in a simulator that tracks Life (Witch): there the tracked Life decides (player, 2026-12-19).
- Low-odds chance effects: expected value, reported separately (player, 2026-12-15).
- Traps' Stealth-triggered notables and trap cooldown / limit: not now (player, 2026-12-15).
- Speed / cooldown nodes value lumpily (threshold effects in deterministic rotations); averaging over jittered runs
  would smooth this at ~5x search time: declined (player, 2026-12-16).
- Ascendancy stays fixed in searches.
- Flagged, not valued: defensive / utility / pack-only lines (Substitution, Teachings, Maim, Blind, Fork / Pierce, ...);
  `tools/scan_unmodelled.py` lists lines neither PoB nor the simulator models.

Next (none requested yet; ask the player before starting):
- Witch / Blood Mage: import the character once it is further along (BloodyKith?) and set its profile; tree and
  support searches for the Witch (line screening is the Shadow's). On demand only (player 2026-12-20: when a question
  makes them relevant): packs (3 tendrils, 2 chains with 20% more per chain, kills, the Corrupted Blood cap at a
  monster's Life; Bonestorm's spikes on several enemies), curses once one is picked, supports that add Corrupted
  Blood, Dominate, enemy damage filling Blood Reservoir, Pin duration lines.

Shadow:
1. Bleeding: the Obsidian Dagger's "Ambushing Hits with this weapon inflict Bleeding" is computed by PoB but not
   simulated (no bleed damage, no damaging-ailment condition for Weak Points).
2. Duplicity (in the build since 2026-12-16) isn't modelled.
3. Tree optimiser: enemy on Low Life (boss below 35% for part of the fight) as a blended condition; dead-end clusters
   as option menus; seed respec searches with the current tree too; pack metrics beyond the single-target `bon`
   measure.
4. Necrotic: Lethal Venom as an ascendancy swap, Plague Bearer, Herald of Plague's poison spread.
5. Code: `Sim.__init__` queries PoB before all state exists (the `hasattr` guards); poisons are positional lists.
   Fix when adding Bleeding: initialise state first, and move the target's state (Impales, poisons, bleeds, Wither)
   into its own class (architecture review 2026-12-19, finding 8).
6. Validation against in-game tooltips via screenshots; the measurements in `IN_GAME_TESTS.md`; confirm the remaining
   assumed rules.
