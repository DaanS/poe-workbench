"""The Witch's simulator: Blood Mage mechanics over time, on top of SimCore.

PoB supplies every hit (Exsanguinate's tendril, any other skill), its Life cost, its leech and the gem numbers. This
module adds what PoB can't express as one hit:
- Corrupted Blood on the target (1.0: a pool, not damage over time): a hit that inflicts it (the skill's gem stat
  inflict_%_of_damage_as_corrupted_blood_on_hit, e.g. Exsanguinate 200%) adds that share of its damage, capped at half
  the target's Life; any other damage then removes as much as it deals and the target loses that again (extra damage,
  source 'Corrupted Blood'). Hits that inflict it don't remove it.
- Life, only as far as Blood Reservoir needs: costs (Life % + flat Life, Sanguimancy's included, as PoB computes them),
  leech instances (PoB's amount per hit over its leech duration, only into missing Life; without Sanguine Tides they
  end when Life is full), regeneration, Life Remnants (one per hit at most every few seconds, picked up at a playstyle
  rate, may overflow maximum Life). No damage taken.
- Blood Reservoir: stores a share of the Life recovered by leech and of remnant Life, up to the gem's maximum; using
  it starts Blood Expulsion (damage per second = stored blood, 4 s, longer when fuller), which removes Corrupted Blood.

Mana is not modelled. Rules and their status: rules.py (Witch / Blood Mage section).
"""
import re
from .core import SimCore
from .rules import value

STEP = 0.05          # seconds per Life / damage-over-time slice
CB_STAT = 'inflict_%_of_damage_as_corrupted_blood_on_hit'
SANGUINE_TIDES = 'Life Leech effects are not removed when Unreserved Life is Filled'
# tree / item lines the simulator reads itself (PoB ignores them, or applies them to other remnants only):
# key -> regex with the number as group 1
LINES = {
    'remnant_effect': r'^Remnants you create have (\d+)% increased effect$',
    'remnant_extra': r'^(\d+)% chance to create an additional Remnant$',
    'remnant_twice': r'^(\d+)% chance for Remnants you create to grant their effects twice$',
    'remnant_regen': r'^Regenerate (\d+(?:\.\d+)?)% of maximum Life per second if you have collected a Remnant Recently$',
    'cast_speed_per_spell': r"^(\d+)% increased Cast Speed for each different Spell you've Cast in the last eight seconds$",
}
NOTED = [r'^Remnants can be collected from \d+% further away$']    # read, not valued: rule life_remnant_pickup_pct


class WitchSim(SimCore):
    def __init__(self, oracle, extra_lines=(), enemy_life=None, boss=True):
        """enemy_life: the target's maximum Life, for the Corrupted Blood cap (None: no cap; a boss with far more
        Life than the pool reaches). boss: the target is a unique monster (Pin threshold, rule pin_boss_poise_more_pct)."""
        SimCore.__init__(self, oracle, extra_lines)
        info = self.o.info()
        self.skill_order = []
        for sk in info['skills']:
            if sk['name'] not in self.skill_order:
                self.skill_order.append(sk['name'])
        self.skills = set(self.skill_order)
        lines = [ln['line'] for ln in info.get('lines', [])] + self.extra_lines
        self.sanguine_tides = any(SANGUINE_TIDES in ln for ln in lines)
        if self.sanguine_tides:
            self.build_lines_used.append(SANGUINE_TIDES)
        self.bl = {}
        for ln in lines:
            for key, pat in LINES.items():
                m = re.match(pat, ln.strip())
                if m:
                    self.bl[key] = self.bl.get(key, 0) + float(m.group(1))
                    self.build_lines_used.append(ln.strip())
            if any(re.match(pat, ln.strip()) for pat in NOTED):
                self.build_lines_used.append(ln.strip() + '  (not valued: set life_remnant_pickup_pct)')
        base = self.o.query(self.skill_order[0], **self._static_cfg())
        self.max_life = base['Life']
        self.life = float(self.max_life)
        self.regen = base.get('LifeRegenRecovery') or 0.0
        self.low_life_pct = base.get('LowLifePercentage') or 35
        self.enemy_level = base.get('enemyLevel')
        self.monster_life = base.get('monsterLife')       # a normal monster of the enemy's level
        self.enemy_life = enemy_life
        self.leeches = []                                 # [Life per second, end time]
        self.cb = 0.0                                     # Corrupted Blood on the target
        self.cb_until = None                              # expiry, only with --rule cb_duration_s > 0
        self.reservoir = None
        if 'Blood Reservoir' in self.skills:
            st = self.o.query('Blood Reservoir', **self._static_cfg())['levelStats']
            self.reservoir = dict(
                max=st['leech_bearer_maximum_stored_physical_damage'],
                leech_pct=st['leech_bearer_gains_%_of_base_physical_damage_to_deal_per_second_from_total_life_recovery_per_minute_from_leech'],
                remnant_pct=st['leech_bearer_gains_%_of_base_physical_damage_to_deal_per_second_from_life_remnants_life_restored'])
        self.stored = 0.0
        self.expulsions = []                              # [damage per second, end time]
        self.remnant = None
        if 'Life Remnants' in self.skills:
            st = self.o.query('Life Remnants', **self._static_cfg())['levelStats']
            self.remnant = dict(life=st['life_remnants_gain_per_globe'],
                                every=st['life_remnants_spawn_remnant_on_hit_vs_enemy_every_X_ms'] / 1000)
        self.next_remnant = 0.0
        self.remnant_pickups = []                         # (time, chance picked up) for "collected Recently"
        self.spells_cast = []                             # (time, spell) for Cast Speed per different Spell
        self.boss = boss
        self.pin = 0.0                                    # Pin buildup, % of the target's threshold
        self.pinned_until = None
        self._skill_cache = {}
        self.st = dict(life_spent=0.0, leech=0.0, regen=0.0, remnant_life=0.0, remnants=0.0, unpaid=0, uses=0,
                       min_life=self.life, life_seconds=0.0, cb_inflicted=0.0, cb_capped=0.0, cb_removed=0.0,
                       cb_expired=0.0, stored=0.0, expulsions=0, expelled=0.0, pins=0, pinned_s=0.0, full_s=0.0)

    # --- PoB --------------------------------------------------------------------------------------
    def _skill(self, skill, stat_set=None):
        """PoB's result for one use of `skill` in the current state: crit recently, your Life (Full / Low Life), the
        target Pinned, Cast Speed per different spell cast recently, extra lines."""
        mods = list(self.extra_lines)
        n = self.different_spells()
        if n and self.bl.get('cast_speed_per_spell'):
            value('different_spells_before_this_cast')
            mods.append('%g%% increased Cast Speed' % (self.bl['cast_speed_per_spell'] * n))
        cfg = {'customMods': '\n'.join(mods)} if mods else {}
        if self.pinned():
            cfg.update(conditionEnemyPinned=True, conditionEnemyImmobilised=True)
        return self._q(skill, stat_set, **cfg)

    def _life_states(self):
        """Your Life as tracked (rule life_conditions_from_tracked_life): on Full Life at or above maximum (remnant
        overflow included), on Low Life at or below PoB's LowLifePercentage."""
        value('life_conditions_from_tracked_life')
        return [(1.0, dict(conditionFullLife=self.life >= self.max_life - 1e-9,
                           conditionLowLife=self.life <= self.low_life_pct / 100 * self.max_life))]

    def different_spells(self):
        """Different spells cast in the 8 s before now."""
        return len({sp for t, sp in self.spells_cast if t > self.t - 8 and t < self.t - 1e-9})

    def pinned(self):
        return self.pinned_until is not None and self.t < self.pinned_until - 1e-12

    def _pin(self, r, hits):
        """Pin buildup from this use's hits: PoB's buildup per hit against a normal monster of the enemy level,
        divided by a unique boss's larger threshold."""
        per = r.get('PinBuildupAvg') or 0
        if per <= 0 or self.pinned():
            return
        if self.boss and 'enemyIsBoss=None' in self.o.base_args:   # PoB's buildup is against a normal monster
            per /= 1 + value('pin_boss_poise_more_pct') / 100
        value('pin_buildup_resets')
        self.pin += per * hits
        if self.pin >= 100:
            self.pin = 0.0
            self.pinned_until = self.t + value('pin_duration_s')
            self.st['pins'] += 1

    def hit_damage(self, skill, stat_set=None):
        return self._skill(skill, stat_set).get('AverageDamage') or 0.0

    def payoff_skill(self):
        """The build's first damaging skill that doesn't inflict Corrupted Blood (the one that cashes it in)."""
        if 'payoff' not in self._skill_cache:
            self._skill_cache['payoff'] = None
            for name in self.skill_order:
                if name in ('Blood Reservoir', 'Life Remnants'):
                    continue
                r = self.o.query(name, **self._static_cfg())
                if (r.get('AverageDamage') or 0) > 0 and not (r.get('levelStats') or {}).get(CB_STAT):
                    self._skill_cache['payoff'] = name
                    break
        return self._skill_cache['payoff']

    # --- Corrupted Blood ----------------------------------------------------------------------------
    def cb_cap(self):
        return value('cb_cap_pct_of_life') / 100 * self.enemy_life if self.enemy_life else None

    def _inflict_cb(self, amount):
        self.st['cb_inflicted'] += amount
        new = self.cb + amount
        cap = self.cb_cap()
        if cap is not None and new > cap:
            self.st['cb_capped'] += new - cap
            new = cap
        self.cb = new
        if value('cb_duration_s'):
            self.cb_until = self.t + value('cb_duration_s')

    def _remove_cb(self, damage):
        """`damage` taken by the target removes as much Corrupted Blood and is lost again: the extra damage."""
        if not value('cb_doubles_life_loss') or self.cb <= 0 or damage <= 0:
            return 0.0
        x = min(damage, self.cb)
        self.cb -= x
        self.st['cb_removed'] += x
        self._add_dmg(x, 'Corrupted Blood')
        return x

    # --- Life ---------------------------------------------------------------------------------------
    def _pay(self, cost):
        self.st['uses'] += 1
        if cost <= 0:
            return
        if self.life < cost:
            self.st['unpaid'] += 1          # rule unpaid_costs_still_cast: cast anyway, count it
        self.st['life_spent'] += cost
        self.life = max(0.0, self.life - cost)
        self.st['min_life'] = min(self.st['min_life'], self.life)

    def _leech(self, r, hits):
        amount = (r.get('LifeLeechAmountPerHit') or 0) * hits
        if amount > 0:
            dur = r.get('LifeLeechDuration') or 1.0
            self.leeches.append([amount / dur, self.t + dur])

    def _store(self, amount):
        if not self.reservoir or amount <= 0:
            return
        if not value('blood_reservoir_stores_while_expelling') and self.expelling():
            return
        add = min(amount, self.reservoir['max'] - self.stored)
        self.stored += add
        self.st['stored'] += add

    def _remnant_on_hit(self):
        if not self.remnant or self.t < self.next_remnant:
            return
        self.next_remnant = self.t + self.remnant['every']
        p = value('life_remnant_pickup_pct') / 100
        gain = self.remnant['life'] * p                  # expected value, picked up right away
        if any(k in self.bl for k in ('remnant_effect', 'remnant_extra', 'remnant_twice')):
            value('remnant_lines_apply_to_life_remnants')
            gain *= (1 + self.bl.get('remnant_effect', 0) / 100) * (1 + self.bl.get('remnant_extra', 0) / 100) \
                * (1 + self.bl.get('remnant_twice', 0) / 100)
        self.remnant_pickups.append((self.t, p * (1 + self.bl.get('remnant_extra', 0) / 100)))
        self.st['remnants'] += p * (1 + self.bl.get('remnant_extra', 0) / 100)
        self.st['remnant_life'] += gain
        self.life += gain
        if not value('remnant_overflow_stays'):
            self.life = min(self.life, float(self.max_life))
        if self.reservoir:
            self._store(gain * self.reservoir['remnant_pct'] / 100)

    # --- time ---------------------------------------------------------------------------------------
    def _advance(self, dt):
        end = self.t + dt
        while self.t < end - 1e-12:
            cuts = [end, self.t + STEP] + [e for _, e in self.leeches] + [e for _, e in self.expulsions]
            if self.cb_until is not None:
                cuts.append(self.cb_until)
            b = min(c for c in cuts if c > self.t + 1e-12)
            h = b - self.t
            # Blood Expulsion: unscalable damage per second, removes Corrupted Blood
            for dps, e in self.expulsions:
                if e > self.t + 1e-12:
                    d = dps * h
                    self._add_dmg(d, 'Blood Expulsion')
                    self.st['expelled'] += d
                    if value('cb_removed_by_dot'):
                        self._remove_cb(d)
            # Life: leech and regeneration fill missing Life; only the leech part fills the reservoir
            missing = max(0.0, self.max_life - self.life)
            ls = sum(rate for rate, e in self.leeches if e > self.t + 1e-12) * h
            rs = (self.regen + self._remnant_regen()) * h
            if missing > 0 and ls + rs > 0:
                rec = min(missing, ls + rs)
                lp = rec * ls / (ls + rs) if value('recovery_shared_by_rate') else min(rec, ls)
                self.life += rec
                self.st['leech'] += lp
                self.st['regen'] += rec - lp
                if self.reservoir:
                    self._store(lp * self.reservoir['leech_pct'] / 100)
            if not self.sanguine_tides and self.life >= self.max_life - 1e-9:
                self.leeches = []                            # leech effects end when Life is full
            self.st['life_seconds'] += self.life * h
            if self.life >= self.max_life - 1e-9:
                self.st['full_s'] += h
            if self.pinned():
                self.st['pinned_s'] += min(h, self.pinned_until - self.t)
            SimCore._advance(self, h)
            self.leeches = [x for x in self.leeches if x[1] > self.t + 1e-12]
            self.expulsions = [x for x in self.expulsions if x[1] > self.t + 1e-12]
            if self.cb_until is not None and self.t >= self.cb_until - 1e-12:
                self.st['cb_expired'] += self.cb
                self.cb, self.cb_until = 0.0, None

    def _remnant_regen(self):
        """Life per second from "Regenerate N% of maximum Life per second if you have collected a Remnant Recently",
        at the chance that a remnant was picked up in the past 4 s."""
        pct = self.bl.get('remnant_regen')
        if not pct:
            return 0.0
        value('remnant_regen_recently_window')
        self.remnant_pickups = [(t, p) for t, p in self.remnant_pickups if t > self.t - value('recently_s')]
        none = 1.0
        for _, p in self.remnant_pickups:
            none *= max(0.0, 1 - p)
        return pct / 100 * self.max_life * (1 - none)

    # --- actions ------------------------------------------------------------------------------------
    def _record(self, action, dmg, note=''):
        self.log.append((round(self.t, 3), action, round(dmg, 1), round(100 * self.life / self.max_life), note))

    def cast(self, skill, stat_set=None, hits=1):
        """One use of `skill`: pay its Life cost, its hits land (inflicting or removing Corrupted Blood, leeching,
        maybe a remnant), then the use time passes. Returns the damage dealt (hits + Corrupted Blood removed)."""
        r = self._skill(skill, stat_set)
        self._pay((r.get('LifeCost') or 0) + (r.get('LifePercentCost') or 0) * self.max_life / 100)
        per_hit = r.get('AverageDamage') or 0.0
        cb_pct = (r.get('levelStats') or {}).get(CB_STAT) or 0
        total, cb_before = 0.0, self.cb
        for _ in range(hits):
            self._add_dmg(per_hit, skill)
            total += per_hit
            if not (cb_pct and value('cb_inflicting_hits_dont_remove')):
                total += self._remove_cb(per_hit)
            if cb_pct:
                self._inflict_cb(per_hit * cb_pct / 100)
            if per_hit > 0:
                self._remnant_on_hit()
        if per_hit > 0:
            self._leech(r, hits)
            self._crit_hits(r.get('CritChance'), hits)
            self._pin(r, hits)
        if 'Spell' in (r.get('skillTypes') or ()):
            self.spells_cast = [x for x in self.spells_cast if x[0] > self.t - 8] + [(self.t, skill)]
        note = 'CB %.0f -> %.0f' % (cb_before, self.cb) if (cb_pct or cb_before) else ''
        if self.pinned():
            note = (note + '; ' if note else '') + 'Pinned'
        elif self.pin:
            note = (note + '; ' if note else '') + 'Pin %.0f%%' % self.pin
        if self.reservoir:
            note = (note + '; ' if note else '') + 'reservoir %.0f%%' % (100 * self.stored / self.reservoir['max'])
        self._record(skill, total, note)
        self._advance(r.use_time)
        return total

    def exsanguinate(self):
        """Exsanguinate's tendrils (single target: rule exsanguinate_tendrils_per_target)."""
        return self.cast('Exsanguinate', 'Tendrils', hits=int(value('exsanguinate_tendrils_per_target')))

    def expelling(self):
        return any(e > self.t + 1e-12 for _, e in self.expulsions)

    def can_expel(self):
        return bool(self.reservoir) and self.stored > 0 and not self.expelling()

    def reservoir_fill(self):
        return self.stored / self.reservoir['max'] if self.reservoir else 0.0

    def expulsion_duration(self):
        """How long Blood Expulsion would last if used now: 4 s, plus up to 100% more when the reservoir is full."""
        fill = self.reservoir_fill()
        more = value('blood_expulsion_more_duration_full_pct') / 100 * (fill if value('blood_expulsion_duration_by_fill') else 1)
        return value('blood_expulsion_duration_s') * (1 + more)

    def blood_reservoir(self):
        """Expel the stored blood: damage per second equal to it, for 4 s plus up to 100% more when full."""
        fill = self.reservoir_fill()
        dur = self.expulsion_duration()
        value('blood_expulsion_unmitigated')     # listed under results: the target takes exactly the stored amount
        dps = self.stored
        if value('blood_expulsion_hits_boss'):
            self.expulsions.append([dps, self.t + dur])
        self.st['expulsions'] += 1
        self._record('Blood Reservoir', 0.0, 'expels %.0f/s for %.1f s (%.0f%% full)' % (dps, dur, 100 * fill))
        self.stored = 0.0
        self._advance(value('blood_reservoir_use_time_s'))

    # --- results ------------------------------------------------------------------------------------
    def summary_lines(self):
        s, L = self.st, self.max_life
        out = ['Life %d: spent %.0f on costs (%d uses, %d unpaid), recovered %.0f by leech, %.0f by regeneration, '
               '%.0f from %.1f Life Remnants; lowest %.0f (%.0f%%), average %.0f%%'
               % (L, s['life_spent'], s['uses'], s['unpaid'], s['leech'], s['regen'], s['remnant_life'], s['remnants'],
                  s['min_life'], 100 * s['min_life'] / L, 100 * s['life_seconds'] / max(self.t, 1e-9) / L)]
        cap = self.cb_cap()
        out.append('Corrupted Blood: inflicted %.0f, removed %.0f (extra damage), %.0f over the cap (%s), %.0f expired, '
                   '%.0f left on the target'
                   % (s['cb_inflicted'], s['cb_removed'], s['cb_capped'],
                      'none: enemy Life not given' if cap is None else '%.0f = %d%% of %.0f enemy Life'
                      % (cap, value('cb_cap_pct_of_life'), self.enemy_life), s['cb_expired'], self.cb))
        if self.reservoir:
            out.append('Blood Reservoir (max %d): stored %.0f, %d expulsions dealt %.0f, %.0f still stored'
                       % (self.reservoir['max'], s['stored'], s['expulsions'], s['expelled'], self.stored))
        if s['pins'] or self.pin:
            out.append('Pin: %d Pins (%s threshold), Pinned %.1f s; buildup left %.0f%%'
                       % (s['pins'], 'unique boss' if self.boss else 'normal monster', s['pinned_s'], self.pin))
        out.append('Enemy level %s (a normal monster of that level has %s Life); no damage taken; mana not modelled'
                   % (self.enemy_level, self.monster_life))
        return out
