# Mechanics status (updated 2026-12-19)

Build: ShadyKith, Shadow / Assassin (`builds/ShadyKith.xml`; level 57 on 2026-12-19, `refresh.sh` prints the
current one). PoB2 0.26.0 (PoE2 1.0). The simulator's mechanics below are the Shadow's; the Witch / Blood Mage's
(planned character, planning build `tests/fixtures/BloodMage-lvl40.xml`) are in their own section near the end.
PoB's part works for any class. Playstyle rules (`rules.PLAYSTYLE`: `remnant_pickup_pct`, `boss_immobilised_once`, `prey_dies_at_next_kill`,
`full_life_pct`) are ShadyKith's defaults and can differ per character (its profile's `rules`).
Two layers: **PoB** computes single hits in a given state; the **simulator** (`tools/sim/`) handles everything over
time. Simulator rules and their status are in `tools/sim/rules.py`.

## PoB setup (`vendor/pob`, branch `local-integration`)

`dev` (Release 0.26.0) plus these open upstream PRs, merged locally:

| PR | What it adds | Notes |
|---|---|---|
| #2773 | melee / area / projectile / spell flags for 1.0 skills with empty `baseFlags` | Without it Jagged Edge, attack-area nodes and melee mods did nothing for all Shadow skills |
| #2770 | Ambushing modifiers, "Are you Ambushing?" config, Lunaris Boost, lucky Ambush hits (Engraved Knife) | Lunaris applies to Strikes from both hands |
| #2740 | PoE2 Impale: choose an Impale source, hits extract | Hits that can inflict Impale never extract (devs' general rule, confirmed by the player) |
| #2809 | Jagged Edge shards | config `jaggedEdgeShards` |
| #2779 | Necrotic Poison | |

Local patches, one `LOCAL PATCH: ...` commit each (source files only):
- Weak Points: parses both "16% increased Damage if ..." conditions; config `conditionExtractedImpalePast8Sec`,
  `conditionInflictedDamagingAilmentPast8Sec`. Same commit: Whispers of the Damned empower (no longer in the build).
- Eye for Trouble: parses "against High Alert Enemies"; config `conditionEnemyHighAlert` ("Is the enemy on High
  Alert?").
- "on targets that are not Poisoned" (Low Tolerance): tied to the enemy Poisoned condition instead of a PoisonStacks
  threshold (whose config count, `multiplierPoisonOnEnemy`, also changes PoB's poison stacking maths); the simulator
  sets `conditionEnemyPoisoned` while a poison is active.
- Single-application ailment inputs (CalcOffence): per hand `PoisonSourceHitMin/Max`, `PoisonSourceCritMin/Max`,
  `PoisonPerSourceDPS`, for the simulator's own stack selection (no parser change, no ModCache commit).
- "with Skills / Spells that cost Life" and "Spells which cost Life gain" also count percentage Life costs
  (`LifePercentCost`): Sacrificial Blood's spell damage now applies to Exsanguinate (5% Life; +40% line: 70.5 -> 97.6
  per hit on the planning build). 2026-12-19.

`Data/ModCache.lua` (PoB's cache of parsed modifier lines) is generated, never edited: each parser change or merge is
followed by a separate `LOCAL: regenerate ModCache ...` commit. Without it PoB serves stale parses.

### Workflow
The PRs and local patches are saved in this repo as a linear patch series, `patches/pob/series/` (one patch per PR,
including any conflict resolution from merging it, then one per `LOCAL PATCH`; ModCache left out), applying on the
upstream commit in `patches/pob/BASE`. `vendor/pob` itself is git-ignored, so the series is the backup.

Each checkout has its own `vendor/pob` (git worktrees too), built from `patches/pob/` by `tools/pob_sync.sh`: on first
use it fetches BASE from GitHub (one snapshot) and applies the series (about a minute); when `patches/pob/` changes
(a merge, a branch switch) the next PoB run rebuilds it. It leaves `vendor/pob` alone while it has uncommitted changes
(a patch in progress) and refuses to drop commits that aren't exported. It never runs git in another checkout.

Changing a PoB parser/config line (any checkout, worktrees included):
1. Edit `vendor/pob/src/Modules/ModParser.lua` / `ConfigOptions.lua`, test with
   `bash tools/pob_headless.sh builds/ShadyKith.xml --regenerate-mod-cache --parse="<line>"`.
2. `bash tools/pob_patch.sh "<what>"`: regenerates ModCache, commits `LOCAL PATCH: <what>` + `LOCAL: regenerate
   ModCache after <what>`, exports `patches/pob/` (checking the series replays to the same code).
3. Note the patch in the list above; `tests/golden.py`; commit `patches/pob/` with the rest. Other checkouts pick it up
   after the merge, by themselves.

Adding an upstream PR: `git -C vendor/pob fetch origin pull/<N>/head:pr-<N>`, `git -C vendor/pob merge --no-edit pr-<N>`
(on a ModCache conflict keep either side, it's regenerated), regenerate and commit ModCache as in step 3, then steps 4-5
(add the PR to the table).

Rebuilding (fresh clone, or a newer upstream `dev` after a PoB release):
```
git -C vendor/pob fetch origin dev                   # newer upstream only
bash tools/pob_rebuild.sh origin/dev                 # or no argument: rebuild on patches/pob/BASE exactly
bash tools/pob_headless.sh builds/ShadyKith.xml --coverage
bash tools/pob_export_patches.sh                     # after a rebase onto newer upstream: new BASE
```
`pob_rebuild.sh` keeps the old branch as `local-integration-before-<timestamp>`, applies the series with `git am -3`
and regenerates + commits ModCache. A patch that no longer applies stops `git am`: resolve and
`git -C vendor/pob am --continue`, or `git -C vendor/pob am --skip` for a PR upstream has merged (then drop it from the
table); finish with `bash tools/pob_rebuild.sh --finish`. Tested 2026-12-19: the series replays identically on BASE and
applies cleanly 20 upstream commits earlier. Simulator caches (`builds/cache/`) are keyed by the build, the oracle
script and the `vendor/pob` content (its tree, plus uncommitted changes), so they go stale on their own; rebuilding the
same series gives the same tree (checked 2026-12-19), so checkouts share answers.

## Modelled
**In PoB (per hit):** every tree node (Shadow variants) and item line except those listed below; Spirit and
reservation (per weapon set); Ambush bonuses (From the Shadows, lucky Ambush hits); Impale stored damage per source;
Jagged Edge shard damage (melee only); Weak Points; one poison application (its crit / damage-roll spread); sub-skills (Grasp of Darkness, Shade Dash,
Virulent Burst; Death's Dagger and Backstab exist but have unhandled stats) and stat sets (Blade of Night [Ambushing], Ethereal Knives [Stealth]);
swap-weapon skills (Shrapnel Trap).

**In the simulator (over time):** Stealth/Ambush, Darkness, Rage (shared bar), High Alert, Shroud uses + Second Wind + kill resets, Shades and their dashes,
Shadow Assault combo + Ambush skip + Crescendo, Shade echoes of melee Ambushes, Impales on the target (incl. Spectral
from Ethereal Knives [Stealth]), Jagged Edge shard timers, Weak Points timers, poison stacking, Viper Strike empower +
Virulent Burst, Whirling Blades, Shrapnel Trap uses, weapon swaps, Grasp of Darkness, Shadow Extraction, Bloodstalker.

**Eye for Trouble / High Alert**: entering Stealth (Shroud, Bloodstalker) puts the enemy on High Alert (player, from the
tooltip) for 8 s (assumed, Misc.lua's HighAlert duration); the simulator sets PoB's `conditionEnemyHighAlert`, PoB adds
the 30% increased damage.

**Rage**: Rage I on Shadow Assault (and its Shade Dash) grants 3 Rage per melee hit, including Shadow Assault's Shade
dashes (assumed). PoB applies 1% more Attack damage per Rage to every attack (`multiplierRage`, set from the
simulator's Rage at the start of each use). Lost at 5/s after 4 s without gaining any. Rage and Darkness share one bar
capped at maximum Darkness (player, from the tooltips): gaining one while the bar is full removes as much of the
other. `--rule rage_max=0` turns Rage off.

**Tree lines PoB ignores, modelled by the simulator** (engine `BUILD_LINES`, read from the build's tree/item lines;
`Sim(extra_lines=[...])` adds lines for testing / valuing nodes):
- Shade limit (+N), Shade duration (% increased), Spectral Shades (Shade hits get 100% physical -> chaos, via PoB);
- maximum Impales (+N);
- Torturer's Thrill (Impale magnitude per Impale extracted in the past 8 s), Festering Wounds (poison magnitude per
  Impale on the target), Commandments of Silence (chaos damage per Darkness spent in the past 8 s): passed to PoB as
  config `customMods` for each use;
- remnants: collect all (pickup 100%), chance for an extra remnant / effects twice (expected value), increased
  remnant effect (Oath of the Brotherhood: 20%);
- Regenerate N Darkness per second; Grim Bargain's version only while you have crit recently (the same per-hit crit
  chance as "Critical Hit Recently"; what-if lines in `sim_trash_clip.py`, the gem reserves 60 Spirit);
- Wither on Ambushing dagger hits (expected stacks; 5% increased damage over time taken per stack, max 10, 1.0);
- Haunted near Shades (poison inflicted while you have a Shade deals 10% more).
PoB doesn't apply partially parsed tree lines, so nothing is counted twice. In PoB, "increased Chaos Damage" does not
scale poison; it only matters for chaos hits (e.g. Spectral Shades).
**Poison stacking**: only the strongest poisons up to the skill's limit deal damage (Viper Strike 2 while dual
wielding, seen in-game; others 1). PoB's `PoisonDPS` is a steady-state "strongest of all applications in one
duration" value for spamming that skill alone (Viper: 14.5 applications, so ~90% a crit near the top roll: 166 DPS,
against ~60 for an average application). The simulator instead keeps every application as PoB's single-application
spread (crit or not at the hand's crit chance, uniform damage roll) and computes the expected sum of the strongest N
active ones, so the selection depends on how often the rotation really poisons (rules `poison_strongest_stay`,
`viper_poison_limit`). This halved Viper's poison in the boss rotations (2026-12-15).

**Conditions that hold part of the time** are blended: PoB is asked with and without the condition and the results
are averaged by its probability. Critical Hit Recently (below) and on Full Life (rule `full_life_pct`, default 0 =
PoB's default; Killer Instinct's 40% increased Attack Damage). **Enemy Poisoned** is passed to PoB whenever a poison
is active on the target (e.g. Low Tolerance's "on targets that are not Poisoned" then only counts for the first).
**Critical Hit Recently**: PoB defaults to "no crit recently", which overvalues lines like "if you haven't dealt a
Critical Hit Recently" (14.5% crit chance, several hits a second). The simulator keeps every hit's crit chance for 4 s
and blends PoB's results with and without the condition by the chance of no crit in that window (rule
`crit_recently_tracked`; Shade hits count as yours). The footer prints the fight's average.
Chance-based effects are counted at expected value and their expected trigger counts are printed under each result.

**Impales store the hit as dealt**: the stored damage per Impale is PoB's value in the current state (Rage, High
Alert, Weak Points, Ambush), not a fixed per-skill number.

**Stealth** is broken by any attack used from it, which makes that attack an Ambush: Viper Strike, Blade of Night,
Shadow Assault, Shadow Extraction, Whirling Blades. Ethereal Knives [Stealth] and traps don't break it (player).

**Darkness** (PoB has no Darkness at all; the simulator reads its sources from the build through the oracle's `info`):
- Gained on entering Stealth from a skill with Conceal (10), plus any "Gain N Darkness when you enter Stealth" line.
  Maximum 30 plus "to Maximum Darkness" / "% increased maximum Darkness" lines. Decays at 5/s once 30 s have passed
  since the last gain (Misc.lua constants).
- An Ambushing use consumes all of it (assumed, from guides) for 2% more damage per Darkness. "Skills that consume Darkness
  count as consuming N% increased amount" (Darkness Effect, 8%) raises the count: 10 Darkness counts as 10.8, so +21.6%.
- The more multiplier scales the hit, the Impale it stores and its poison. It applies to the whole Ambush:
  Virulent Burst, Shade echoes, and Shadow Assault's Shade dashes (assumed).
- Whirling Blades from Stealth gets one extra projectile per Darkness counted (rounded down). The same share of those
  hits as of a normal volley.
- Darkness lines in the build that the simulator doesn't recognise are printed as NOT modelled under every result.
- Also gained: 3 per Engulf explosion remnant x 80% picked up (player estimate), and 1 per Impale inflicted on an
  Engulfed target (Spectral included; player-confirmed), capped at 50 per second (tooltip). Packs: a hit Impales every
  Engulfed enemy it lands on (`enemies_hit`; `sim_trash_clip.py` reads it per Ambush from a recording's HUD).
  Bloodstalker has no Conceal now, so it gives none.

**Grasp of Darkness** (Blade of Night): every Blade of Night hit (normal or Ambush) Engulfs the target for PoB's
duration (6 s). Applying it deals no damage (player). The target explodes when killed (packs: every kill while the
pack is Engulfed), Immobilised (boss: once, right after the first Ambush 10 s or later, per the player's "stunned
once, usually in a burst window") or when Shadow Extraction consumes it. The explosion is a Grasp of Darkness hit
(PoB's damage; extracts an Impale; not Ambushing, assumed) plus a remnant.

**Shadow Extraction**: two hits per use (PoB counts one). On an Engulfed target it consumes the debuff (explosion)
and manifests a regular Shade (player) that Backstabs (both daggers, PoB's damage). From Stealth it is an Ambush
(player): Darkness consumed, echoed by the Shades that were already there; the Backstab counts as Ambushing (assumed).

**Bloodstalker**: spell, 9 s cooldown, 1 use, same kill reset as Shroud; enters Stealth and creates a Shade, no
damage. Packs: the Prey is assumed to die at the next kill within 8 s, triggering Death's Dagger on 3 other enemies
(area damage, not in the single-target totals). Boss: the Prey never dies, so it is a second Stealth + Shade.

**Necrotic Poison** (PoB: unlimited stacks; the simulator tracks the target's poisons itself):
- Two kinds on the target. Regular poison: per-skill limit (Viper Strike 2, others 1); the strongest deal damage, the
  others stay on the target until they expire. Necrotic: every stack deals damage. Wither and Haunted apply to both.
- Viper's Bite (both daggers, melee strike, uses an empowered Virulent Burst): turns every regular poison on the
  target into Necrotic Poison, also those beyond the limit (player saw up to 10 stacks), same strength, duration
  refreshed to its full length (assumed). From Stealth an Ambush with Shade echoes. Its serpent (heavily Poisoned
  targets) is assumed not to trigger on bosses (`vipers_bite_serpent_on_boss`).
- Cobra Lash (projectile, no Shade echoes): on a Poisoned target, removes its regular poisons and inflicts one Necrotic
  Poison per hit valued from Cobra Lash's own hit (PoB with 100% poison chance; assumed).
- Lethal Venom (what-if; ascendancy): poisons 30% faster (PoB); only one regular poison on a target at a time; a
  regular poison that expires comes back as Necrotic for a fixed 16 s at the same strength, at 50% expected value.
- Necrosectomy: increased Impale Magnitude per Necrotic stack (expected stacks), passed to PoB. Instilled Venom: each
  attack hit Withers (4 s) with 10% chance per Necrotic stack (expected value, capped at 100%).

## Witch / Blood Mage (simulator `tools/sim/witch.py`, 2026-12-19)
Sources: PoB's gem data and poe2db.tw tooltips / keyword texts (both good, neither infallible). Rules with status
and source: `rules.py`, Witch / Blood Mage section. Question script: `tools/sim_bloodmage.py`.

**What PoB does** (checked on the planning build): builds Exsanguinate (Blood Barbs), Life Remnants (Sanguimancy) and
Blood Reservoir (Sanguine Tides) from the tree at a level that follows the character (10 at level 40); computes
Exsanguinate's hit, Life costs (5% Life; Sanguimancy's "Base Life Cost equal to Base Mana Cost" is parsed) and leech
(incl. monster leech resistance by level; no maximum leech rate in 1.0). It does not compute Corrupted Blood (its
"Damage over Time" stat set returns 0), remnants or the reservoir.

**Exsanguinate**: Blood Barbs (2 points: Sanguimancy is free) or an Offering Wand (level 38); not a gem from uncut gems
(item-granted, like the wand skills). Fires tendrils at up to 3 targets, chains 2 times with 20% more damage per
chain, 1 s cast, 15% crit. On a boss one tendril hits (assumed; chains need other enemies).

**Corrupted Blood (1.0)**, from the keyword text (https://poe2db.tw/us/Corrupted_Blood): not damage over time but a pool
on the target. A hit that inflicts it adds the gem's % of the damage dealt (Exsanguinate 200%), up to half the
target's maximum Life. Life the target loses to damage removes as much Corrupted Blood and is lost again (doubled);
loss beyond the pool isn't doubled. Hits that inflict it can't remove it, so **Exsanguinate alone never cashes it in**:
another skill (or damage over time, assumed) has to. Excess Life recovery removes it harmlessly. No duration is given
(assumed none; `--rule cb_duration_s=1` reads PoB's hidden 1 s duration: then a 1 s payoff skill comes too late).
The extra Life loss doesn't leech (assumed).

**Life** (only as far as Blood Reservoir needs it): starts full; costs come off it (a use costing more than your Life is
still cast and counted as unpaid); leech instances (PoB's amount per hit over its duration) and regeneration fill only
missing Life, sharing it by rate; without Sanguine Tides leech ends when Life is full. Life Remnants: one per hit at most
every 3 s, 112 Life at gem level 10, picked up at `life_remnant_pickup_pct` (assumed 50%, a playstyle rule), may
overflow maximum Life (the overflow stays until spent, assumed). No damage taken (the player's rule for conditions on
your own Life; enemy damage would fill the reservoir further).

**Blood Reservoir** (https://poe2db.tw/us/Blood_Reservoir): stores 100% of Life recovered by leech and 200% of Life from
remnants, up to the gem's maximum (1760 at level 10). Using it (instant, assumed) starts Blood Expulsion: unscalable
physical damage per second equal to the stored blood, for 4 s plus up to 100% more by how full it was (proportional,
assumed), within 3 m (the boss is assumed in range); it removes Corrupted Blood (assumed). One expulsion at a time; the
reservoir refills meanwhile (assumed). Its damage depends only on Life recovered, i.e. on your Life costs and remnants,
not on damage modifiers.

**Conditions on your own Life** (player, 2026-12-19): where a simulator tracks Life (the Witch), "on Full Life" and "on
Low Life" lines come from the tracked Life at each use (Full: at or above maximum, remnant overflow included; Low: at
or below PoB's `LowLifePercentage`). Elsewhere `full_life_pct` stays a "build for it" option (0 by default). On the
planning build you are on Full Life about 25% of the fight (`full%` in `sim_bloodmage.py`): average Life is ~97%,
but mostly just below maximum.

**Tree lines the simulator reads itself** (PoB parses them but doesn't apply them to Life Remnants, or drops the
condition): "Remnants you create have N% increased effect", "N% chance to create an additional Remnant", "N% chance for
Remnants you create to grant their effects twice" (applied to Life Remnants at expected value, assumed),
"Regenerate N% of maximum Life per second if you have collected a Remnant Recently" (at the chance a remnant was picked
up in the past 4 s), "N% increased Cast Speed for each different Spell you've Cast in the last eight seconds" (counts
the different spells of the 8 s before each cast; PoB drops the condition and would give a flat N%). Remnant pickup
range is listed but not valued: it is what `life_remnant_pickup_pct` estimates. Regeneration fills missing Life before
leech can, so regeneration lines take fill away from the reservoir (Vigorous Remnants: -0.4k on the planning build).

**Pin** (https://poe2db.tw/us/Keywords "Pinned"; PoB `CalcOffence` poise buildup): some skills and lines make damage
build Pin (Bone Cage: "Hits are Pinning", as though dealing 50% more damage; Touch of the Grave: "Physical Spell
Critical Hits build Pin"). PoB gives the buildup per hit as % of the Pin threshold (`PinBuildupAvg`); the simulator
adds it up, Pins at 100% for 3 s (`pin_duration_s`), then starts again (no decay or immunity, assumed), and while Pinned
looks PoB up with "enemy Pinned / Immobilised" (Ossification, Excruciation and other Pinned / Immobilised lines). A
unique boss has 500% more threshold (PoB's MonsterUnique2; its extra 213% for map bosses is not counted for campaign
bosses). On the planning build Bone Cage Pins a level-40 boss about once a minute (3 s of 60), a normal monster every
~12 s; Touch of the Grave adds little on a boss (Exsanguinate's 15% crits: 0.7% buildup per hit). `--normal` in
`sim_bloodmage.py` uses a normal monster's threshold. Pin duration lines (Pinned support) aren't read yet.

**Sacrificial Blood** ("N% increased Spell Damage with Spells that cost Life") applies to Exsanguinate since the local
patch of 2026-12-19 (PoB only checked flat Life costs; list above).

**Bonestorm** (channelled payoff; PoB act_int.lua, https://poe2db.tw/us/Bonestorm): PoB computes one spike only (the
stage count its formula multiplies by is never set). The simulator channels: one stage per PoB skill time (0.125 s,
scaled by cast speed) adds as many spikes as the skill fires projectiles, up to 20, at least 300 ms; the Life cost per
second (Sanguimancy: equal to the mana cost, 20/s at gem level 10) is paid while channelling. On release every spike
hits with its projectile and its explosion (assumed; 36 + 25 at gem level 10), each hit removing Corrupted Blood,
leeching, rolling crits. Impale (200% more magnitude) only adds to *attack* hits, so it gives a spell Witch nothing.
Result (2026-12-20, planning build, 60 s boss): Bonestorm alone 29.3k, + Blood Reservoir 42.1k: the best rotation.
Exsanguinate until its pool covers a whole release (9 casts), then Bonestorm: 15.6k (32.1k with the reservoir);
Exsanguinate's 70 + 141 doubled per second is less than Bonestorm's ~490 per second. Exsanguinate + Blood Reservoir
alone: 29.3k (Blood Expulsion removes the pool: +8.5k).

**Enemy armour** (checked 2026-12-21; applies to every character): every PoB run already uses PoB's monster armour for
the enemy level (`data.monsterArmourTable`: 418 at 40, 1,250 at 57, 2,023 at 65): the "Is the enemy a Boss?" setting
fills the enemy armour placeholder from it and PoB applies the placeholder; `enemyArmour=N` overrides it. poe2db's
monster pages match the table times the monster's own armour bonus (a level-65 Maraketh trial boss: 2,023 x 1.7 =
3,439); campaign bosses' own bonuses aren't known, so bosses count as normal monsters (on demand: per boss from
poe2db). Armour only reduces hits, and smaller hits more: Exsanguinate at level 40 loses 29% (99.5 -> 70.5 per hit),
Bonestorm's small spikes likewise; Blood Expulsion and Corrupted Blood (not hits) are unaffected. Armour Break is not
modelled yet, so these are the unbroken numbers.

Result on the planning build (level 40, no gear, 60 s boss, 2026-12-19): Exsanguinate only 4.3k; Bone Cage only 7.5k;
Exsanguinate until the pool covers a Bone Cage hit, then Bone Cage 9.9k (Corrupted Blood +3.9k); + Blood Reservoir when
full or before the fight ends 27.3k (two expulsions 16.7k). Remnants gave most of the stored blood; without them leech
couldn't pay the costs (Life reached 0). The reservoir's size makes its tooltip reading the first thing to check in
game (IN_GAME_TESTS.md).

## Not modelled (numbers missing or approximate)
| Mechanic | Effect |
|---|---|
| Herald of Plague's poison spread | not in any rotation yet |
| Plague Bearer / Serpent Bearer (store poison damage, release as Necrotic Poison) | not modelled |
| Viper's Bite serpent; Cobra Lash chains from Stealth | boss rotations only; serpent off by default |
| Engulf explosion and Death's Dagger damage to other enemies in a pack; the pack is one representative target | pack numbers are rough; area damage reported separately |
| Whirling Blades: how many projectiles hit one target (Ricochet); PoB leaves out "35% more projectiles while dual wielding" | projectile counts are parameters |
| Prospero's Coins / Soul Contracts | not modelled |
| Dagger Stab Ambush ("both weapons Hit separately with 30% less damage") | Dagger Stab opener off |
| Bleeding (off-hand Obsidian Dagger: "Ambushing Hits with this weapon inflict Bleeding"; PoB: 50% bleed chance averaged over both hands) | PoB computes `BleedChance` / `BleedDPS`, the simulator adds no bleed damage and doesn't count it as a damaging ailment (Weak Points' ailment line stays off unless poison is applied). Doesn't matter for one-shots; boss totals somewhat low (not measured) |
| Duplicity (in the build since 2026-12-16) | not modelled |
| Per-hit crit spread | hits use PoB's crit-averaged damage; results are expected values. With ~14 hits per Blade of Night Ambush (Shade echoes included) the spread is small; a per-hit Monte Carlo was done once (2026-12-19), assuming each echo rolls its own crit |
| Witch: packs (3 tendrils, chains, kills, the Corrupted Blood cap at a normal monster's Life), Bonestorm's Power Charge explosions and its spikes on other enemies, Dominate, curses (Whispers of the Flesh; uptime and delay), supports that add Corrupted Blood, enemy damage filling Blood Reservoir, Skill Effect Duration on Blood Expulsion (PoB has no duration for it), Pin duration lines, enemy Armour Break (enemy armour cuts Exsanguinate's hit a lot: 70 to 25 at 5,000 armour) | single-target boss numbers only; the payoff skill counts at PoB's per-cast damage |
| Mana (costs, regeneration, flasks) | deliberately left out: every result assumes you can pay (the Witch simulator tracks Life, not mana). Sustain is a yes/no judgement the player makes (2026-12-18); check a skill's cost with `pob_headless.sh --main=Skill --outputs=ManaCost,ManaPerSecondCost,ManaRegenRecovery` |

Still-unparsed lines (`--coverage`): Darkness Effect (the simulator reads it itself), Eye for Trouble's flask-charge line, Prospero's Blade, charm trigger texts, one
jewel line about Sand Disks.

## Scenario files (`builds/scenarios/`)
- Campaign progress is per character: `builds/progress/<Name>.args`, generated by `tools/sync_progress.py` (quest
  rewards, enemy level). Don't edit.
- `campaign-sustained.args` / `campaign-opener.args`: fixed states for single PoB runs (`pob_headless.sh`), combined
  with a character's progress args. The simulator doesn't use them: it derives the state itself.
- Recordings (`trash-*.json`, `tests-*.json`): read by `clip_hud.py`; each names its character.

## Validation against the game
- PoB numbers have not been compared with in-game tooltips for this character yet (planned via F12 screenshots).
- Darkness was checked against recordings (2026-12-18): the trash replay's Darkness at each Ambush is within ~3 of the
  HUD on average; one remnant ≈ 3 Darkness, one Impale on an Engulfed enemy ≈ 1 (IN_GAME_TESTS.md).
