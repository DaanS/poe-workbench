"""Rotation policies: functions that pick the next action for a Sim. A factory takes its options and returns
policy(sm); Sim.run calls it whenever the character is free. Shared by the question scripts (sim_*.py) and the
shared rotations (sim/rotations.py).
"""


def stealth_skill(sm, bloodstalker):
    if sm.can_shroud():
        return sm.shroud
    if bloodstalker and sm.can_bloodstalk():
        return sm.bloodstalker
    return None


def spectral(sm):
    return sum(1 for _, spec in sm.impales if spec)


def viper_empowered_first(bs):
    """sim_viper's best boss rotation: Stealth -> 1 throw -> Viper Ambush, spend the empowered attacks before
    re-stealthing, throw knives when the target has no Impales left."""
    def p(sm):
        if sm.stealth:
            if not getattr(sm, '_thrown', False):
                sm.ethereal_knives(); sm._thrown = True
            else:
                sm.viper_strike(); sm._thrown = False
        elif sm.empowered_bursts == 0 and stealth_skill(sm, bs):
            stealth_skill(sm, bs)()
        elif not sm.impales:
            sm.ethereal_knives()
        else:
            sm.viper_strike()
    return p


def viper_spectral20(bs, keep_engulfed=False):
    """sim_impale_gens' best: Stealth -> knives from Stealth until 20 Spectral Impales -> Viper Ambush; out of Stealth
    knives when the target has no Impales, else Viper Strike. keep_engulfed: Blade of Night first whenever the boss
    isn't Engulfed, so Impales on it generate Darkness."""
    def p(sm):
        if sm.stealth:
            if spectral(sm) < 20:
                sm.ethereal_knives()
            else:
                sm.viper_strike()
        elif keep_engulfed and not sm.engulfed():
            sm.blade_of_night()
        elif stealth_skill(sm, bs):
            stealth_skill(sm, bs)()
        elif not sm.impales:
            sm.ethereal_knives()
        else:
            sm.viper_strike()
    return p


def bon_se(bs, stealth=True, knives=False):
    """Blade of Night to Engulf, Shadow Extraction to consume it (explosion + Backstab Shade + remnant).
    stealth: Stealth up before the Shadow Extraction so it ambushes. knives: from Stealth, throw knives for Spectral
    Impales first (while the Engulf lasts; Impales on an Engulfed boss give Darkness) and refill with knives when the
    target has no Impales."""
    def p(sm):
        if sm.stealth:
            if not sm.engulfed():
                sm.blade_of_night()          # Engulf ran out while in Stealth: Ambush with Blade of Night
            elif knives and spectral(sm) < 20 and sm.engulfed_until - sm.t > 0.8:
                sm.ethereal_knives()
            else:
                sm.shadow_extraction()
        elif not sm.engulfed():
            sm.blade_of_night()
        elif stealth and stealth_skill(sm, bs):
            stealth_skill(sm, bs)()
        elif knives and not sm.impales:
            sm.ethereal_knives()
        else:
            sm.shadow_extraction()
    return p


def ek20_shadow_assault(bs, crescendo_first=False):
    """Guide rotation: Stealth when available; in Stealth throw knives until the target has 20 Impales, then Ambush
    with Shadow Assault (skips to the Final Strike); otherwise spam Shadow Assault. crescendo_first: take the
    Crescendo repeat of the Final Strike before re-stealthing."""
    def p(sm):
        if sm.stealth:
            if len(sm.impales) < 20:
                sm.ethereal_knives()
            else:
                sm.shadow_assault()
        elif crescendo_first and sm.crescendo_pending:
            sm.shadow_assault()
        elif stealth_skill(sm, bs):
            stealth_skill(sm, bs)()
        else:
            sm.shadow_assault()
    return p


def bon_spam(bs):
    """Guide rotation: Stealth when available, Blade of Night Ambush, spam Blade of Night until Stealth is back."""
    def p(sm):
        if not sm.stealth and stealth_skill(sm, bs):
            stealth_skill(sm, bs)()
        else:
            sm.blade_of_night()
    return p


def bon_oneshot():
    """Trash loop: Shroud, Blade of Night Ambush that kills its target (a Shroud use comes back on the kill when
    empty), next Ambush on a fresh enemy. Records the damage each target takes (Shroud's hit + the Ambush with its
    Shade echoes) in sm.ambush_hits."""
    def p(sm):
        if not hasattr(sm, 'ambush_hits'):
            sm.ambush_hits = []
        if not sm.stealth and sm.can_shroud():
            sm.shroud_start = len(sm.events)     # Shroud's own hit lands on the same target (rule shroud_hits_target)
            sm.shroud()
        elif sm.stealth:
            sm.blade_of_night()
            sm.ambush_hits.append(sum(d for _, d, _ in sm.events[getattr(sm, 'shroud_start', 0):]))
            sm.kill()
        else:
            sm.blade_of_night()     # no Shroud use left (does not happen while every Ambush kills)
    return p


def mean_ambush(sm, skip=3):
    """Average damage of one Blade of Night Ambush after the first `skip` (Shades / Darkness warm-up)."""
    hits = getattr(sm, 'ambush_hits', [])[skip:] or getattr(sm, 'ambush_hits', [0])
    return sum(hits) / len(hits)


def consumer(bs, skill, refill):
    """Same Impale supply, different consumer: Stealth when available; in Stealth knives to 20 Impales, then Ambush
    with `skill`; out of Stealth spam `skill` (refill: knives when the target has no Impales)."""
    def p(sm):
        use = sm.blade_of_night if skill == 'BoN' else sm.shadow_extraction
        if sm.stealth:
            if len(sm.impales) < 20:
                sm.ethereal_knives()
            else:
                use()
        elif stealth_skill(sm, bs):
            stealth_skill(sm, bs)()
        elif refill and not sm.impales:
            sm.ethereal_knives()
        else:
            use()
    return p


def vs_convert(bs, n, converter='bite', bite_ambush=False):
    """Viper Strike loop with a converter every n Viper Strikes. Stealth: 1 knife throw, then the Ambush (Viper Strike,
    or Viper's Bite when bite_ambush and the target has poisons to convert). Out of Stealth: re-stealth once the
    empowered attacks are spent, knives when the target has no Impales, the converter after n Viper Strikes."""
    def convert(sm):
        (sm.vipers_bite if converter == 'bite' else sm.cobra_lash)()
        sm._since = 0

    def p(sm):
        sm._since = getattr(sm, '_since', 0)
        if sm.stealth:
            if not getattr(sm, '_thrown', False):
                sm.ethereal_knives(); sm._thrown = True
            else:
                sm._thrown = False
                if bite_ambush and sm.regular_poisons():
                    convert(sm)
                else:
                    sm.viper_strike(); sm._since += 1
        elif sm.empowered_bursts == 0 and stealth_skill(sm, bs):
            stealth_skill(sm, bs)()
        elif sm._since >= n and sm.regular_poisons():
            convert(sm)
        elif not sm.impales:
            sm.ethereal_knives()
        else:
            sm.viper_strike(); sm._since += 1
    return p


# --- Witch / Blood Mage (sim/witch.py) ---------------------------------------------------------------

def exsanguinate_only():
    """Exsanguinate spam: its own Corrupted Blood is never removed (hits that inflict it can't)."""
    def p(sm):
        sm.exsanguinate()
    return p


def skill_only(skill, spikes=None):
    """One skill spammed (e.g. the payoff skill without Exsanguinate, as a reference); a channelled skill is
    released at `spikes` spikes (None: the most allowed)."""
    def p(sm):
        sm.use(skill, spikes)
    return p


def exsanguinate_payoff(skill=None, spikes=None):
    """Exsanguinate until the Corrupted Blood on the target covers a whole use of the payoff skill (the build's first
    damaging skill that doesn't inflict it, or `skill`; a channelled one: its whole release at `spikes`), then the
    payoff skill."""
    def p(sm):
        pay = skill or sm.payoff_skill()
        if pay and sm.cb >= sm.payoff_damage(pay, spikes):
            sm.use(pay, spikes)
        else:
            sm.exsanguinate()
    return p


def with_reservoir(base, fill_pct=100, dump_at_end=True):
    """`base`, plus Blood Reservoir whenever it is at least fill_pct% full and not already expelling. dump_at_end: also
    when the fight ends before the expulsion would (the blood would otherwise be lost when the window closes)."""
    def p(sm):
        ending = dump_at_end and sm.fight_end - sm.t <= sm.expulsion_duration() if sm.can_expel() else False
        if sm.can_expel() and (sm.reservoir_fill() >= fill_pct / 100 - 1e-9 or ending):
            sm.blood_reservoir()
        else:
            base(sm)
    return p
