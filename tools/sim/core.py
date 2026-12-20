"""What every class's simulator shares: the clock, the event log, PoB lookups with conditions blended by their
probability, the run loop and the damage totals. Class mechanics live in subclasses: engine.Sim (Shadow),
witch.WitchSim (Witch / Blood Mage).
"""
from .rules import value
from .oracle import Result


def _blend_many(res):
    """Weighted average of PoB results [(weight, result)] (numbers, also inside dicts); other values from the first."""
    out = dict(res[0][1])
    for k, v in res[0][1].items():
        if isinstance(v, bool) or not isinstance(v, (int, float, dict)):
            continue
        vals = [(w, r.get(k)) for w, r in res]
        if isinstance(v, dict):
            if all(isinstance(x, dict) for _, x in vals):
                out[k] = _blend_many(vals)
        elif all(isinstance(x, (int, float)) and not isinstance(x, bool) for _, x in vals):
            out[k] = sum(w * x for w, x in vals)
    return out


def _blend(a, b, q):
    """(1-q)*a + q*b for numbers (also inside dicts); other values from a."""
    out = {}
    for k, v in a.items():
        w = b.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and isinstance(w, (int, float)) and not isinstance(w, bool):
            out[k] = (1 - q) * v + q * w
        elif isinstance(v, dict) and isinstance(w, dict):
            out[k] = _blend(v, w, q)
        else:
            out[k] = v
    return out


class SimCore:
    """A timeline: policy(sim) picks an action whenever the character is free; actions add damage events and move
    the clock with _advance(dt), which subclasses extend with their own state over time."""

    def __init__(self, oracle, extra_lines=()):
        value('enemy_armour_level_table')          # PoB's own enemy armour, listed in the footer
        value('boss_armour_as_normal_monster')
        self.o = oracle
        self.t = 0.0
        self.log = []                 # (time, action, damage, ..., note): per-class tuples, see _record
        self.events = []              # (time, damage, source)
        self.extra_lines = list(extra_lines)    # tree/item lines to add (testing, node valuation)
        self.crit_log = []            # (time, crit chance of a hit) for "Critical Hit Recently"
        self.crit_q_seconds = 0.0     # for the average chance of "no crit recently" over the fight
        self.chance_triggers = {}     # chance-based effect -> expected number of triggers
        self.build_lines_used = []    # build lines the simulator read itself (printed under results)

    # --- PoB lookups -----------------------------------------------------------------------------
    def no_crit_recently(self):
        """Chance you have NOT dealt a Critical Hit in the past 4 s, from every hit's crit chance."""
        self.crit_log = [(t, p) for t, p in self.crit_log if t > self.t - value('recently_s')]
        q = 1.0
        for _, p in self.crit_log:
            q *= 1 - p
        return q

    def _q(self, skill, stat_set=None, **cfg):
        """PoB lookup with conditions that hold only part of the time as probabilities: "Critical Hit Recently"
        (from the hits in the past 4 s) and conditions on your own Life (_life_states: rule full_life_pct, or the
        tracked Life where a simulator tracks it). PoB's results for each combination are blended by its probability."""
        crit = 1 - self.no_crit_recently() if value('crit_recently_tracked') else 0.0
        combos = []
        for c, pc in ((True, crit), (False, 1 - crit)):
            for pf, life_cfg in self._life_states():
                if pc * pf >= 0.005:
                    combos.append((pc * pf, dict(conditionCritRecently=c, **life_cfg)))
        tot = sum(w for w, _ in combos)
        res = [(w / tot, self.o.query(skill, stat_set, **{k: v for k, v in x.items() if v}, **cfg)) for w, x in combos]
        if len(res) == 1:
            return res[0][1]
        return Result(_blend_many(res))

    def _life_states(self):
        """[(probability, PoB conditions on your own Life)] for a lookup. Simulators that don't track Life: on Full
        Life for the share of the fight in rule full_life_pct (a "build for it" option, 0 by default)."""
        full = value('full_life_pct') / 100
        return [(full, dict(conditionFullLife=True)), (1 - full, dict(conditionFullLife=False))]

    def _static_cfg(self):
        """Config for lookups of fixed skill data (cooldowns, uses): just the extra lines."""
        return {'customMods': '\n'.join(self.extra_lines)} if self.extra_lines else {}

    def _crit_hits(self, crit_chance_pct, n=1):
        """Note n hits at this crit chance (for "Critical Hit Recently")."""
        self.crit_log.extend([(self.t, (crit_chance_pct or 0) / 100)] * n)

    # --- time ------------------------------------------------------------------------------------
    def _advance(self, dt):
        """Move the clock by dt; subclasses add their state over time and call this last (or set self.t)."""
        if value('crit_recently_tracked'):
            self.crit_q_seconds += self.no_crit_recently() * dt
        self.t += dt

    def _add_dmg(self, amount, source):
        if amount:
            self.events.append((self.t, amount, source))

    def _after_action(self):
        """Called after every policy step (e.g. timed kills)."""

    def run(self, policy, seconds):
        self.fight_end = seconds      # policies may use it (e.g. spend a resource before the fight ends)
        while self.t < seconds:
            policy(self)
            self._after_action()
        self._advance(0)
        return self

    # --- results ---------------------------------------------------------------------------------
    def damage_by(self, t):
        return sum(d for (tt, d, _) in self.events if tt < t)

    def damage_breakdown(self, t=None):
        out = {}
        for tt, d, src in self.events:
            if t is None or tt < t:
                out[src] = out.get(src, 0) + d
        return out

    def summary_lines(self):
        """Class-specific lines printed above the shared footer (report.footer)."""
        return []
