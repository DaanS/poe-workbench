# Things to test more accurately in-game (some time)

Numbers the simulator currently takes from estimates or assumptions. Each one names the setting to change once it's
measured: `--rule name=value` for rules in `tools/sim/rules.py`, otherwise the script option. Playstyle rules
(`rules.PLAYSTYLE`) are per character: put a measured value in that character's `builds/profiles/<Name>.json`
`rules`. Everything below is ShadyKith's (Shadow); add a section per character.

## ShadyKith (Shadow / Assassin)

| What | Current value | Where it's set | Why it matters |
|---|---|---|---|
| Ethereal Knives that hit one boss per throw | 7 (player: "5 to 10") | `--knives` | Impales and Darkness per throw |
| Whirling Blades that hit one boss per use | 10 (Ricochet I on it) | fixed at 10 in `sim_impale_gens.py` | Whirling Blades as a generator |
| Shrapnel Trap: does it trigger right away, and how often does the spray hit? | right away, 1 hit x 3 Impales | `trap_triggers_immediately`, `shrapnel_impales_per_hit` | Trap as a generator |
| Share of Darkness remnants picked up | 80% (player estimate) | `remnant_pickup_pct` | Darkness in Blade of Night / Shadow Extraction loops |
| Darkness per Impale on an Engulfed enemy (cap 50/s is from the tooltip) | 1 per Impale | `darkness_per_impale_on_engulfed` | Darkness in rotations that keep the boss Engulfed |
| Does the Backstab of the Shadow Extraction Shade count as Ambushing (gets Darkness / Ambush bonuses)? | yes (assumed) | `backstab_ambushing` | Shadow Extraction Ambush rotations ~3-4% |
| Does an Ambush use up all Darkness, and does the bonus reach Virulent Burst, Shade echoes and Shade dashes? | yes, yes (assumed) | `ambush_consumes_all_darkness`, `darkness_whole_ambush` | Every Stealth rotation |
| How many enemies Death's Dagger hits in a typical pack | 3 | `Sim(dd_enemies_hit=...)` | Bloodstalker's pack-clearing value (area damage only) |
| How long enemies stay on High Alert after you enter Stealth | 8 s | `high_alert_duration_s` | Eye for Trouble uptime (~7% in Stealth rotations) |
| Do Shadow Assault's Shade dashes give you Rage? Does each dagger hit count (3 Rage each)? | yes, yes | `shade_hits_grant_rage` | How fast Rage fills (Shadow Assault guide rotation 62.1k without Shade Rage vs 63.5k) |
| Shade echoes deal 50% less damage | 50% (guides) | `shade_echo_less_damage_pct` | Every Ambush with Shades up |
| Does the Viper's Bite serpent ever trigger on a boss ("heavily Poisoned" targets)? | never | `vipers_bite_serpent_on_boss` | Viper's Bite rotations (more Necrotic Poison, extra hits) |
| Does a poison converted by Viper's Bite keep its strength, and get its full duration again? | yes, yes (assumed) | `converted_poison_duration_refreshed` | Necrotic stacks in Viper's Bite loops |
| Cobra Lash on a Poisoned target: how many Necrotic Poisons does it leave, and do the old poisons disappear? | 1 per hit, yes (assumed) | `cobra_lash_replaces` | Cobra Lash loops |
| Lethal Venom: does the re-inflicted Necrotic Poison keep the original strength (and the 30% faster rate) for its 16 s? | same strength (assumed) | `lethal_venom_same_strength` | Lethal Venom what-ifs |
| Remnants you pick up per Blade of Night Ambush in trash (Engulfed enemies killed, picked up) | about 3 (estimate from the no-Impale recording 2026-12-18: ~9 Darkness per Ambush besides Conceal; Ethereal Knives Impales on Engulfed enemies may be part of it) | `sim_trash_clip.py --kills` (default 3) | Oath of the Brotherhood's value |
| Does Grim Bargain's Darkness regeneration need a crit in the past 4 s? | yes (gem data) | `sim_trash_clip.py` | Grim Bargain's value. Spirit: it reserves 60, which today means dropping Jagged Edge (player 2026-12-18): not worth it, see README |
| Measured 2026-12-18 (tests recording): one remnant gives about 3 Darkness; a Blade of Night strike on an Engulfed enemy with the Impale support about 1 per Impale | done | `remnant_darkness`, `darkness_per_impale_on_engulfed` | |
| Does each Shade echo roll its own crit, or copy the crit of the hit it repeats? | own roll (assumed) | only in the one-off crit spread check (MECHANICS.md) | How uneven a crit-heavy tree's Ambushes are |
| Does the Darkness bar keep its width and stand for your new maximum when maximum Darkness goes up (A Debt to Darkness)? | yes (assumed) | `clip_hud.py --max-darkness` | Reading recordings after taking +maximum Darkness |
