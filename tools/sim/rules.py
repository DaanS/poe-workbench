"""Mechanic rules the simulator uses, each with its source and status.

status: "data"      = from game data: vendor/pob (gem stats, Data/Misc.lua game constants) or poe2db.tw tooltips
                      and keyword texts (cited by URL)
        "player"    = confirmed by the player
        "assumed"   = not confirmed yet; results depending on it say so
        "profile"   = set for this character in builds/profiles/<Name>.json (PLAYSTYLE rules only)
        "override"  = changed for one run with --rule name=value

Most rules are how the game works and hold for every character. PLAYSTYLE rules describe how a character is played
(pickup habits, fight flow); each character's profile can set its own value (use_character), else the default here.
"""

RULES = {
    'shade_lifetime_s': dict(value=6.0, status='data', source='Misc.lua BaseShadeLifetimeMs=6000'),
    'shade_limit': dict(value=3, status='data', source='Misc.lua BaseMaximumNumberOfShadesLimit=3'),
    'shroud_creates_shade': dict(value=True, status='data',
        source='Shroud: "creating a Shade at your previous location"'),
    'shroud_enters_stealth': dict(value=True, status='data', source='Shroud: "enter Stealth"'),
    'ambush_breaks_stealth': dict(value=True, status='data',
        source='poe2db / PoB #2770: an Attack is Ambushing if used in Stealth and it breaks Stealth'),
    'sa_ambush_skips_to_final': dict(value=True, status='data',
        source='Shadow Assault stat active_skill_skips_to_final_strike_when_ambushing'),
    'sa_combo_length': dict(value=3, status='data', source='Shadow Assault: "Strike rapidly three times"'),
    'final_strike_creates_shade': dict(value=True, status='data',
        source='Shadow Assault: "the Final Strike creating a Shade that dashes through enemies"'),
    'other_shades_repeat_dash': dict(value=True, status='data',
        source='Shadow Assault: "causing any other Shades you have to teleport to the target and repeat the dash"'),
    'crescendo_repeats_final': dict(value=True, status='data',
        source='Crescendo: "Final Strike ... can be performed twice in succession"'),
    'second_wind_uses': dict(value=2, status='data', source='Second Wind: twice as many Cooldown Uses'),
    'shroud_reset_on_kill': dict(value=True, status='data',
        source='Shroud stat skill_reset_a_cooldown_charge_only_from_empty_on_kill_with_any_skill: "Killing an enemy '
               'resets this Skill\'s Cooldown if it has no uses available and you are not in Stealth" (one use)'),
    'final_strike_player_hit': dict(value=True, status='data',
        source='Shadow Assault statset_index_for_third_animation_combo_index=1: the 3rd strike (Final Strike) is a '
               'player hit using the Shade Dash stat set'),
    'final_strike_new_shade_dashes': dict(value=True, status='data',
        source='Shadow Assault: "the Final Strike creating a Shade that dashes through enemies"; Shade Dash has '
               'skill_duplicants_ignore_inherent_damage_penalty (Shades hit at full damage)'),
    # Player-confirmed (2026-12-15)
    'shade_dashes_not_ambushing': dict(value=False, status='player',
        source="Shadow Assault's Shade dashes work like regular Shade echoes of an Ambush attack: when the Final "
               "Strike ambushes, the dashes are ambushing too (full damage: Shade Dash has "
               "skill_duplicants_ignore_inherent_damage_penalty)"),
    # Impale (player answers 2026-12-15 + data)
    'impale_max_stacks': dict(value=20, status='data', source='Misc.lua ImpaleMaximumStacks=20'),
    'impales_until_extracted': dict(value=True, status='player', source='"for all practical purposes, Impales last until extracted"'),
    'extract_strongest_first': dict(value=True, status='player', source='guides + player: each hit extracts the strongest Impale'),
    'every_hit_extracts_one': dict(value=True, status='player',
        source='player test: one Viper Strike Ambush with 3 Shades extracted 12 Impales = 4 attackers x (2 dagger hits + Virulent Burst)'),
    'impaling_hits_dont_extract': dict(value=True, status='player', source='devs: a hit that can inflict Impale cannot extract'),
    'spectral_impale_area_pct': dict(value=60, status='player',
        source='Misc.lua SpectralImpaleAoEDamagePercentage=0.6; player: tooltip says full damage AND the area hit'),
    'jagged_edge_shard_per_extraction': dict(value=True, status='player',
        source='Jagged Edge: "extracting Impales coats your Melee Weapons in shards"; player: shards expire independently'),
    'ek_standard_more_impale_magnitude_pct': dict(value=100, status='data',
        source='Ethereal Knives [Standard] active_skill_impale_magnitude_+%_final=100 ([Stealth] has none)'),
    'shades_echo_triggered_hits': dict(value=True, status='player',
        source='player test above: Shade echoes include Virulent Burst'),
    'shrapnel_impales_per_hit': dict(value=3, status='data', source='Shrapnel Trap inflict_impale_X_times_on_hit = 3'),
    # Assumed (impale-related)
    'echo_impales_scaled': dict(value=True, status='assumed',
        source='Impales applied by a reduced-damage echo store proportionally less (only matters for impaling echoes)'),
    'impale_over_limit_drops_weakest': dict(value=True, status='assumed', source='a 21st Impale removes the weakest'),
    'shroud_hits_target': dict(value=True, status='assumed',
        source="Shroud's minor damage near the Shade hits the target (melee range), so it also extracts an Impale"),
    'viper_ambush_dashes_and_bursts': dict(value=True, status='assumed',
        source='Viper Strike: "If the target is further away, dash ... and Trigger Virulent Burst"; an Ambush from Stealth is assumed to be from range'),
    'viper_empowered_attacks': dict(value=3, status='data',
        source='Viper Strike stat ..._empower_the_next_X_melee_attacks_to_trigger_poison_nova = 3 (gem level 6)'),
    'ek_stealth_keeps_stealth': dict(value=True, status='player',
        source='Ethereal Knives [Stealth] does not break Stealth (any number of throws); Whirling Blades does'),
    'traps_keep_stealth': dict(value=True, status='player',
        source='throwing a trap (Shrapnel Trap) does not break Stealth, so it is never an Ambush'),
    'trap_triggers_immediately': dict(value=True, status='assumed',
        source='Shrapnel Trap thrown at a boss triggers right away and its spray hits the boss once'),
    'poison_strongest_stay': dict(value=True, status='player',
        source='only the strongest poisons up to the stack limit deal damage (PoB model; player 2026-12-15: assume PoB is '
               'right, consistent with how Impales behave). Each application is PoB\'s single-application spread '
               '(crit or not at your crit chance, uniform damage roll); the expected sum of the strongest N is computed'),
    'viper_poison_limit': dict(value=2, status='player',
        source='2 Viper Strike poison stacks on enemies while dual wielding (player, in-game)'),
    'vipers_bite_converts_all': dict(value=True, status='player',
        source="Viper's Bite converts every regular poison on the target, also those beyond the stack limit "
               "(player saw up to 10 Necrotic stacks after it, 2026-12-16)"),
    'converted_poison_duration_refreshed': dict(value=True, status='assumed',
        source='a converted poison keeps its strength and gets its full duration again (gem: "duration is refreshed")'),
    'vipers_bite_serpent_on_boss': dict(value=False, status='assumed',
        source="Viper's Bite serpent (heavily Poisoned targets) does not trigger on bosses"),
    'cobra_lash_replaces': dict(value=True, status='assumed',
        source='Cobra Lash hitting a Poisoned target removes its regular poisons and inflicts one Necrotic Poison per '
               'hit valued from Cobra Lash\'s own hit (PoB with 100% poison chance)'),
    'lethal_venom_same_strength': dict(value=True, status='assumed',
        source='Lethal Venom: the re-inflicted Necrotic Poison has the original strength for a fixed 16 s '
               '(false: the original total damage spread over 16 s)'),
    'poison_stack_limit_default': dict(value=1, status='assumed',
        source='Viper Strike gets "+1 Poison from this Skill at the same time while Dual Wielding", implying a base of 1 per skill'),
    'high_alert_on_entering_stealth': dict(value=True, status='player',
        source='in-game Stealth tooltip: enemies become High Alert when you ENTER Stealth (PoB constants are named '
               'HighAlert...OnStealthBroken...; player reading of the tooltip wins)'),
    'high_alert_duration_s': dict(value=8.0, status='assumed',
        source='Misc.lua HighAlertOnStealthBrokenDuration=8, counted from entering Stealth; the boss is in range '
               '(HighAlertEnemiesOnStealthBrokenRadius=80, 8 m)'),
    # Rage (Rage I on Shadow Assault)
    'rage_max': dict(value=30, status='data', source='Misc.lua BaseMaximumRage=30 (PoB output MaximumRage when available)'),
    'rage_decay_delay_s': dict(value=4.0, status='data', source='Misc.lua BaseRageLossDelayMs=4000 (no Rage gained for 4 s)'),
    'rage_decay_per_s': dict(value=5.0, status='data', source='Misc.lua BaseRageLossPerMinute=300'),
    'rage_darkness_share_bar': dict(value=True, status='player',
        source='in-game tooltips: Rage and Darkness share one bar capped at your maximum Darkness; gaining one while '
               'the bar is full removes as much of the other'),
    'shade_hits_grant_rage': dict(value=True, status='assumed',
        source="Shadow Assault's Shade dashes (Shade Dash, supported by Rage I) grant you Rage like your own hits, "
               "as Shade hits extract Impales like your own"),
    # Third-party guides (not GGG, not PoB data): used by later rotations, not by sim_shades yet
    'shade_echo_melee_ambush': dict(value=True, status='assumed',
        source='guides (fextralife, oslink, raiddex): active Shades in range repeat your melee Ambush attacks'),
    'shade_echo_less_damage_pct': dict(value=50, status='assumed',
        source='guides: Shade echoes deal 50% less damage (the "inherent damage penalty" Shadow Assault ignores)'),
    # Darkness. Gains and "count as consuming" modifiers are read from the build (oracle info); these are the rules.
    'darkness_max': dict(value=30, status='data', source='Misc.lua BaseMaximumDarkness=30 (+ "to Maximum Darkness" lines in the build)'),
    'darkness_more_damage_per_point_pct': dict(value=2, status='data', source='Misc.lua BaseMoreDamagePerDarkness=2'),
    'darkness_decay_delay_s': dict(value=30.0, status='data', source='Misc.lua BaseDarknessDecayDelayMs=30000'),
    'darkness_decay_per_s': dict(value=5.0, status='data', source='Misc.lua BaseDarknessLossPerMinute=300'),
    'ambush_consumes_all_darkness': dict(value=True, status='assumed',
        source='guides: an Ambushing attack consumes all your Darkness for 2% more damage per Darkness consumed'),
    'darkness_whole_ambush': dict(value=True, status='assumed',
        source='the Darkness bonus applies to every hit of the Ambushing use: triggered hits that count as Ambushing '
               '(Virulent Burst) and the Shade echoes / Shade dashes of that Ambush'),
    'darkness_decay_from_last_gain': dict(value=True, status='assumed',
        source='the 30 s decay delay counts from the last time Darkness was gained'),
    'wb_projectiles_per_darkness': dict(value=1, status='data',
        source='Whirling Blades num_additional_projectiles_per_darkness_consumed=1 ("when Ambushing")'),
    'count_as_consuming_affects_projectiles': dict(value=True, status='assumed',
        source='"count as consuming X% increased amount of Darkness" also adds Whirling Blades projectiles (rounded down)'),
    # Grasp of Darkness / Shadow Extraction / Bloodstalker (player answers 2026-12-15 + data)
    'grasp_application_no_damage': dict(value=True, status='player',
        source='applying Engulfed in Darkness deals no damage beyond the hit that applied it, until it explodes'),
    'engulf_explosion': dict(value=True, status='data',
        source='Grasp of Darkness: "Targets that are Engulfed in Darkness also explode if they are killed or Immobilised, '
               'or if the Debuff is Consumed. The explosion deals Attack damage, and leaves behind a Remnant"'),
    'remnant_darkness': dict(value=3, status='data', source='Misc.lua BaseDarknessFromRemnants=3; recording 2026-12-18: single '
        'remnants 2.0-3.9 on the HUD (bar resolution 0.65)'),
    'remnant_pickup_pct': dict(value=80, status='player',
        source='player estimate: most remnants get picked up almost automatically; counted as 80% x 3 Darkness '
               'per explosion (on the in-game test list)'),
    'darkness_per_impale_on_engulfed': dict(value=1, status='player',
        source='Misc.lua DarknessPerInflictedImpaleOnEngulfedInDarknessEnemies=1; player has seen Darkness rise when '
               'Impaling Engulfed enemies (Spectral Impales included)'),
    'darkness_from_impale_cap_per_s': dict(value=50, status='player',
        source='in-game Engulfed in Darkness tooltip: Darkness from Impaling Engulfed enemies is capped at 50 per second '
               '(Misc.lua MaximumDarknessPerSecondFromImpale=5000, in hundredths); sliding 1 s window'),
    'se_hits_per_use': dict(value=2, status='data',
        source='Shadow Extraction: "Hitting targets around you twice" (display_hits_X_additional_times_while_dual_wielding=1); '
               'PoB counts one hit'),
    'se_ambush': dict(value=True, status='player',
        source='Shadow Extraction from Stealth breaks Stealth and empties the Darkness gauge: it is an Ambush'),
    'se_shade_regular': dict(value=True, status='player',
        source='the Shade Shadow Extraction manifests stays as a regular Shade (6 s, counts toward the limit, echoes)'),
    'backstab_ambushing': dict(value=True, status='assumed',
        source="the Shade's Backstab counts as Ambushing (and gets the Darkness bonus) when Shadow Extraction ambushes, "
               "like Shade echoes and Shadow Assault's dashes"),
    'grasp_explosion_ambushing': dict(value=False, status='assumed',
        source='the Engulfed explosion is never Ambushing, even when an Ambush consumed the debuff'),
    'new_shade_skips_own_attack': dict(value=True, status='assumed',
        source='a Shade created by an attack (Backstab Shade) does not also echo that same attack'),
    'boss_immobilised_once': dict(value=True, status='player',
        source='player: most campaign bosses get stunned once, usually during a burst window; modelled as one '
               'Immobilise right after the first Ambush 10 s or later into a boss fight'),
    'prey_dies_at_next_kill': dict(value=True, status='assumed',
        source='packs: the Bloodstalker Prey dies at the first kill after the cast (player: most things die within 8 s)'),
    'recently_s': dict(value=4, status='data', source='"Recently" = the past 4 seconds (game definition)'),
    'enemy_armour_level_table': dict(value=True, status='data',
        source='PoB gives the enemy the monster armour of its level (data.monsterArmourTable via the "Is the enemy a '
               'Boss?" placeholder: 418 at 40, 1,250 at 57); poe2db monster pages match it times the monster\'s own bonus. '
               'Armour Break not modelled'),
    'boss_armour_as_normal_monster': dict(value=True, status='assumed',
        source='a boss has the armour of a normal monster of its level: campaign bosses\' own armour bonuses are unknown '
               '(e.g. a level-65 Maraketh trial boss has +70%, poe2db); per boss from poe2db when a fight needs it '
               '(enemyArmour=N)'),
    'full_life_pct': dict(value=0, status='assumed',
        source='share of the fight you are on Full Life (Killer Instinct: 40% increased Attack Damage while on Full '
               'Life); PoB results with and without it are blended. 0 = PoB default (never). Player 2026-12-15: '
               'Full Life / Low Life / Chaos Inoculation are "build for it" choices (regen/leech, ES gear), not free value. '
               'Not used by simulators that track Life (rule life_conditions_from_tracked_life)'),
    'crit_recently_tracked': dict(value=True, status='assumed',
        source='"Critical Hit Recently" is a probability: every hit (incl. Shade hits) at its PoB crit chance; PoB results '
               'with and without the condition are blended by the chance of no crit in the past 4 s'),
    # Tree lines the simulator models (engine BUILD_LINES); player tooltips 2026-12-15
    'wither_dot_taken_pct_per_stack': dict(value=5, status='player',
        source='1.0 Wither tooltip: 5% increased damage over time taken per stack (was chaos damage taken)'),
    'wither_max_stacks': dict(value=10, status='player', source='1.0 Wither tooltip: max 10 stacks'),
    'haunted_more_dot_pct': dict(value=10, status='player',
        source='Haunted tooltip: damaging ailments inflicted on Haunted enemies deal 10% more damage over time; a boss is '
               'assumed within range of your Shades whenever you have one'),
    'spectral_shade_conversion': dict(value=True, status='player',
        source='Spectral Shades: 100% of physical damage converted to chaos (tooltip); applied to Shade hits (echoes, '
               'Shadow Assault dashes)'),
    # Assumptions: to confirm with the player
    'crescendo_final_creates_shade': dict(value=True, status='assumed',
        source='the repeated Final Strike also creates a Shade and makes the other Shades dash'),
    'shroud_shade_dashes_on_final': dict(value=True, status='assumed',
        source="Shroud's Shade is an ordinary Shade, so it repeats the dash on a Final Strike"),
    'shade_over_limit_replaces_oldest': dict(value=True, status='assumed',
        source='creating a 4th Shade removes the oldest'),
    'shroud_charges_recharge_one_at_a_time': dict(value=True, status='assumed',
        source='cooldown uses come back one by one (each takes the full cooldown)'),
    'start_out_of_stealth': dict(value=True, status='assumed', source='fight starts with no Stealth and no Shades'),

    # ---- Witch / Blood Mage (tools/sim/witch.py). Gem numbers (Corrupted Blood %, reservoir capacity and storage %,
    # Life per remnant, remnant interval) are read from PoB's gem data per level, not kept here.
    # Corrupted Blood (1.0 keyword, https://poe2db.tw/us/Corrupted_Blood)
    'cb_doubles_life_loss': dict(value=True, status='data',
        source='poe2db Corrupted Blood: Life Loss from taking damage removes an equal amount of Corrupted Blood, '
               'doubling the Life lost; Life Loss beyond what can be removed is not doubled (one pool per target)'),
    'cb_cap_pct_of_life': dict(value=50, status='data',
        source='poe2db Corrupted Blood: a target can only have Corrupted Blood up to half its maximum Life'),
    'cb_inflicting_hits_dont_remove': dict(value=True, status='data',
        source='poe2db Corrupted Blood: Hits that inflict Corrupted Blood cannot also remove it with their own damage '
               '(games.gg: another Exsanguinate hit does not cash it in)'),
    'cb_removed_by_dot': dict(value=True, status='assumed',
        source='damage over time (Blood Expulsion) removes Corrupted Blood like hits: the keyword says "Life Loss from '
               'taking damage"; Blood Fever "stops damage over time from removing it", so normally it does'),
    'cb_duration_s': dict(value=0, status='assumed',
        source='Corrupted Blood stays until removed (0 = no expiry): neither the keyword nor the Exsanguinate tooltip '
               'gives a duration. PoB\'s hidden "Damage over Time" stat set has a 1 s base duration, possibly left '
               'over from when it was a DoT; --rule cb_duration_s=1 for that reading (each inflict refreshes it)'),
    'cb_extra_loss_leeches': dict(value=False, status='assumed',
        source='the extra Life Loss from Corrupted Blood is not damage dealt by you: no leech, no remnant'),
    'exsanguinate_tendrils_per_target': dict(value=1, status='assumed',
        source='Exsanguinate "Fires tendrils at up to 3 Targets" (gem): on a single target one tendril hits, and its '
               '2 chains need other enemies (chains never return to the same target)'),
    # Life (only as much as Blood Reservoir needs; mana stays unmodelled)
    'no_damage_taken': dict(value=True, status='player',
        source='player 2026-12-15: conditions on your own Life count as 0 by default; Life only changes by your costs, '
               'leech, regeneration and remnants (enemy damage would fill Blood Reservoir further)'),
    'leech_only_missing_life': dict(value=True, status='data',
        source='leech recovers Life only up to maximum Life (PoB); without Sanguine Tides leech effects end when Life is '
               'full (Sanguine Tides: "Life Leech effects are not removed when Unreserved Life is Filled")'),
    'recovery_shared_by_rate': dict(value=True, status='assumed',
        source='when leech and regeneration together would overfill Life, the missing Life is split between them by '
               'their rates (only the leech part fills Blood Reservoir)'),
    'remnant_overflow_stays': dict(value=True, status='assumed',
        source='Life above maximum from Life Remnants ("can Overflow maximum Life") stays until spent on costs'),
    'life_remnant_pickup_pct': dict(value=50, status='assumed',
        source='share of Life Remnants you pick up (they spawn at the target, every 3 s at most on hit); expected '
               'value. A playstyle estimate: set it per character'),
    'life_conditions_from_tracked_life': dict(value=True, status='player',
        source='player 2026-12-19: where a simulation tracks Life (Witch), "on Full Life" / "on Low Life" come from the '
               'tracked Life at each use (Low Life: PoB\'s LowLifePercentage); elsewhere rule full_life_pct'),
    # Remnant lines from the tree / items (read by witch.py; PoB ignores them for Life Remnants)
    'remnant_lines_apply_to_life_remnants': dict(value=True, status='assumed',
        source='"Remnants you create have N% increased effect", "N% chance to create an additional Remnant" and "N% chance '
               'for Remnants you create to grant their effects twice" also apply to Life Remnants (more Life per remnant, '
               'more remnants); expected value'),
    'remnant_regen_recently_window': dict(value=True, status='assumed',
        source='"Regenerate N% of maximum Life per second if you have collected a Remnant Recently": the chance that at '
               'least one remnant was picked up in the past 4 s (each at the pickup rate), times N%'),
    # Cast speed per different spell (PoB parses only the "increased Cast Speed" part, so ignores the line)
    'different_spells_before_this_cast': dict(value=True, status='assumed',
        source='"N% increased Cast Speed for each different Spell you\'ve Cast in the last eight seconds" counts the '
               'different spells cast in the 8 s before this cast (not the one being cast)'),
    # Pin (PoB: buildup per hit; https://poe2db.tw/us/Keywords "Pinned")
    'pin_boss_poise_more_pct': dict(value=500, status='data',
        source='PoB ConfigOptions: unique monsters have 500% more Poise threshold (MonsterUnique2); PoB\'s "Standard '
               'Boss" adds 213% more for map bosses, not counted for campaign bosses (assumed)'),
    'pin_duration_s': dict(value=3.0, status='data',
        source='PoB Misc.lua PinDuration=3; poe2db: "Pinned lasts for 3 seconds by default" (Pin duration lines not '
               'modelled)'),
    'pin_buildup_resets': dict(value=True, status='assumed',
        source='when the buildup passes the threshold the target is Pinned and the buildup starts again from 0; no buildup '
               'while Pinned; buildup does not decay; no immunity after a Pin'),
    # Bonestorm (PoB act_int.lua: castTime 0.125, base_number_of_allowed_bone_storm_projectiles 20,
    # base_minimum_channel_time_ms 300; https://poe2db.tw/us/Bonestorm). PoB computes one spike (its stage count is
    # never set), so the simulator channels and releases itself.
    'bonestorm_spikes_per_stage': dict(value=True, status='data',
        source='each stage (PoB\'s skill time, 0.125 s scaled by cast speed) adds as many spikes as the skill has '
               'projectiles, up to the 20 allowed (PoB\'s preDamageFunc: channel time = ceil(spikes / projectiles) x time); '
               'at least the 300 ms minimum channel time'),
    'bonestorm_explosion_hits': dict(value=True, status='assumed',
        source='on release every spike hits the target with its projectile and also with its explosion (0.5 m radius; '
               'PoB\'s "Explosion" stat set)'),
    'bonestorm_spikes_hit_pct': dict(value=100, status='assumed',
        source='share of the released spikes that hit a single boss ("release to fire them at enemies"); expected value'),
    'bonestorm_release_time_s': dict(value=0.0, status='assumed',
        source='releasing takes no time beyond the channel, and the spikes land at once (27 m/s projectiles: travel '
               'time ignored)'),
    'channel_cost_per_second': dict(value=True, status='data',
        source='a channelled skill\'s Life cost per second (PoB LifePerSecondCost; with Sanguimancy equal to its mana '
               'cost per second) is paid while channelling; Life reaching 0 counts the use as unpaid'),
    'unpaid_costs_still_cast': dict(value=True, status='player',
        source='results assume costs are paid (player 2026-12-18, mana); a use whose Life cost exceeds your Life is '
               'still cast but counted as unpaid, so the table shows when a rotation is not sustainable'),
    # Blood Reservoir (https://poe2db.tw/us/Blood_Reservoir)
    'blood_expulsion_duration_s': dict(value=4.0, status='assumed',
        source='poe2db Blood Reservoir lists 4 seconds and some sites repeat it, but most give no duration (player '
               '2026-12-20: take it with a grain of salt). Blood Expulsion deals its damage per second for this long, so '
               'the reservoir\'s total scales with it'),
    'blood_expulsion_more_duration_full_pct': dict(value=100, status='assumed',
        source='poe2db Blood Reservoir: stored blood grants up to 100% more Duration (as uncertain as the 4 s)'),
    'blood_expulsion_duration_by_fill': dict(value=True, status='assumed',
        source='the more Duration grows in proportion to how full the reservoir is (half full: 50% more)'),
    'blood_expulsion_unmitigated': dict(value=True, status='assumed',
        source='Blood Expulsion "deals unscalable Physical damage per second equal to the stored blood" (poe2db): '
               'the enemy takes exactly that (no armour or resistance), and it removes Corrupted Blood'),
    'blood_expulsion_hits_boss': dict(value=True, status='assumed',
        source='Blood Expulsion has a 3 m radius around you: you stand within 3 m of the boss while it lasts'),
    'blood_reservoir_use_time_s': dict(value=0.0, status='assumed',
        source='using Blood Reservoir takes no time (castTime 0 in its gem data)'),
    'blood_reservoir_stores_while_expelling': dict(value=True, status='assumed',
        source='the reservoir starts filling again right after it is used, also while the expulsion lasts; one '
               'expulsion at a time'),
}


# rules that describe how a character is played: per character (builds/profiles/<Name>.json "rules")
PLAYSTYLE = {'remnant_pickup_pct', 'boss_immobilised_once', 'prey_dies_at_next_kill', 'full_life_pct',
             'life_remnant_pickup_pct'}
DEFAULTS = {k: dict(r) for k, r in RULES.items()}
READ = set()          # rules the simulator has read in this process (the footer lists only those)


def use_character(name, overrides):
    """Set PLAYSTYLE rules to the character's profile values (others to their defaults). --rule overrides win."""
    for k in PLAYSTYLE:
        if RULES[k]['status'] != 'override':
            RULES[k] = dict(DEFAULTS[k])
    for k, v in (overrides or {}).items():
        if k not in RULES:
            raise SystemExit('profile of %s: unknown rule %r' % (name, k))
        if k not in PLAYSTYLE:
            raise SystemExit('profile of %s: %r is a game rule, the same for every character (PLAYSTYLE rules: %s; '
                             'for a what-if use --rule)' % (name, k, ', '.join(sorted(PLAYSTYLE))))
        if RULES[k]['status'] != 'override':
            RULES[k] = dict(DEFAULTS[k], value=v, status='profile',
                            source='builds/profiles/%s.json (default %r: %s)' % (name, DEFAULTS[k]['value'], DEFAULTS[k]['source']))


def value(name):
    READ.add(name)
    return RULES[name]['value']


def override(spec):
    """Apply 'name=true|false|number' to a rule for this run (marks it as overridden)."""
    name, v = spec.split('=', 1)
    assert name in RULES, 'unknown rule: %s' % name
    v = {'true': True, 'false': False}.get(v.lower(), v)
    if isinstance(v, str):
        v = float(v)
    RULES[name] = dict(RULES[name], value=v, status='override')


def assumed(only_read=False):
    """Assumed rules; only_read: only those the simulator read in this process."""
    return [k for k, r in RULES.items() if r['status'] == 'assumed' and (not only_read or k in READ)]


def from_profiles():
    """Rules set by a character profile in this process (shown in reports)."""
    return [k for k, r in RULES.items() if r['status'] == 'profile']
