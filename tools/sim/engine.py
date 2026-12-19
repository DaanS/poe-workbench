"""Rotation simulator: a timeline of actions over a state, with per-hit damage from the PoB oracle.

The engine owns timing and state: Stealth/Ambush, Darkness, Shades, Shadow Assault combo + Crescendo, Shroud uses,
and the target (Impales, poisons), Jagged Edge shards and Weak Points timers.
PoB (via the oracle) supplies every hit's damage for the state at that moment. The engine adds what PoB
can't express as one hit: which Impale gets extracted, Spectral Impales, Shade echoes, poison stacking over time.

All mechanic rules are in rules.py (with source and status).
"""
import math, re
from .rules import RULES, value
from .oracle import Result

JE_SHARD_DURATION = 8.0   # Jagged Edge stat skill_buff_grants_jagged_edge_base_buff_duration_ms = 8000
WEAK_POINTS_WINDOW = 8.0  # Weak Points: "... in the past 8 seconds"


def _poison_dist(r, hand, scale):
    """One poison application as a distribution: (scale, crit chance, chance on hit, chance on crit,
    non-crit source min, max, crit source min, max). Source damage rolls uniformly (PoB's model); one instance deals
    source damage * PerSourceDPS per second. Without per-hand data: PoB's PoisonDPS as a fixed value."""
    if not hand:
        return ('fixed', (r.get('PoisonDPS') or 0) * scale)
    return ('roll', hand['PoisonPerSourceDPS'] * scale, (hand.get('CritChance') or 0) / 100,
            (hand.get('PoisonChanceOnHit') or 0) / 100, (hand.get('PoisonChanceOnCrit') or 0) / 100,
            hand['PoisonSourceHitMin'], hand['PoisonSourceHitMax'], hand['PoisonSourceCritMin'], hand['PoisonSourceCritMax'])


def _dist_mean(d):
    if d[0] == 'fixed':
        return d[1]
    _, s, pc, ch, cc, hlo, hhi, clo, chi = d
    return s * ((1 - pc) * ch * (hlo + hhi) / 2 + pc * cc * (clo + chi) / 2)


def _survival(d, x):
    """P(this application deals more than x per second)."""
    if d[0] == 'fixed':
        return 1.0 if d[1] > x else 0.0
    _, s, pc, ch, cc, hlo, hhi, clo, chi = d
    def part(lo, hi):
        lo, hi = lo * s, hi * s
        if x < lo:
            return 1.0
        if x >= hi:
            return 0.0
        return (hi - x) / (hi - lo)
    return (1 - pc) * ch * part(hlo, hhi) + pc * cc * part(clo, chi)


_TOPN_CACHE = {}


def _top_n_expected(dists, n, steps=96):
    """Expected sum of the n strongest of independent applications: sum over k<=n of the integral over x of
    P(at least k applications exceed x) (numerically, trapezoid on a grid)."""
    if len(dists) <= n:
        return sum(_dist_mean(d) for d in dists)
    key = (tuple(sorted(dists)), n)
    if key in _TOPN_CACHE:
        return _TOPN_CACHE[key]
    top = max(d[1] if d[0] == 'fixed' else d[1] * max(d[6], d[8]) for d in dists)
    if top <= 0:
        return 0.0
    h = top / steps
    total = 0.0
    prev = None
    for i in range(steps + 1):
        x = i * h
        # P(count of exceeding >= k) for k = 1..n via DP over applications (counts capped at n)
        dp = [1.0] + [0.0] * n
        for d in dists:
            p = _survival(d, x)
            for k in range(n, 0, -1):
                dp[k] = dp[k] * (1 - p) + dp[k - 1] * p if k < n else dp[k] + dp[k - 1] * p
            dp[0] *= 1 - p
        # dp[k] = P(count == k) for k < n, dp[n] = P(count >= n)
        at_least = 0.0
        acc = 1.0
        for k in range(1, n + 1):
            acc -= dp[k - 1]
            at_least += acc
        if prev is not None:
            total += (prev + at_least) / 2 * h
        prev = at_least
    if len(_TOPN_CACHE) > 200000:
        _TOPN_CACHE.clear()
    _TOPN_CACHE[key] = total
    return total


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


class Sim:
    def __init__(self, oracle, supports=None, shroud_cooldown=None, kill_interval=None,
                 knives_hitting=7, shard_cap=7, poison_limits=None, start_impales=(), immobilise_after=None, extra_lines=(),
                 dd_enemies_hit=3):
        """kill_interval: seconds between kills while attacking (packs); None = no kills (single target).
        knives_hitting: Ethereal Knives projectiles that hit the target per throw.
        shard_cap: Jagged Edge maximum shards (gem level dependent).
        poison_limits: {skill: max poisons from that skill on the target at once}.
        immobilise_after: boss fights: the target is Immobilised once, right after the first Ambush at or after this
        many seconds (None = never). dd_enemies_hit: packs: enemies Death's Dagger hits (area damage)."""
        self.o = oracle
        self.t = 0.0
        self.log = []                 # (time, action, damage, shades, note)
        self.events = []              # (time, damage, source) incl. poison ticks and impale damage
        self.area_damage = 0.0        # Spectral Impale area damage (to OTHER enemies; not counted single target)
        self.stealth = False
        self.shades = []              # expiry times
        self.combo = 0
        self.crescendo_pending = False
        supports = supports or {}
        self.crescendo = 'Crescendo I' in supports.get('Shadow Assault', ())
        # target
        self.impales = []             # list of (stored damage, spectral)
        # poisons on the target: [source, distribution, expiry, kind, duration, weight, done]; kind 'regular' (per-skill
        # limit, strongest deal damage; the rest stay on the target) or 'necrotic' (unlimited stacks); weight < 1 for
        # expected-value applications (Lethal Venom); done = Lethal Venom expiry handled
        self.poisons = []
        self.necrotic_damage = 0.0    # poison damage dealt by Necrotic Poison
        self.poison_limits = poison_limits or {}
        self.shards = []              # expiry times of Jagged Edge shards
        self.shard_cap = shard_cap
        self.last_extract = None
        self.last_ailment = None
        self.extractions = 0
        self.knives_hitting = knives_hitting
        self.empowered_bursts = 0     # Viper Strike Ambush: next N melee attacks trigger Virulent Burst
        for stored, spectral in start_impales:
            self.impales.append((stored, spectral))
        # Shroud cooldown uses (extra_lines go to PoB too: cooldown recovery lines from tested nodes)
        self.extra_lines = list(extra_lines)
        self.skills = {sk['name'] for sk in self.o.info()['skills']}
        if 'Shroud' in self.skills:
            sh = self.o.query('Shroud', **self._static_cfg())
            self.shroud_max = int(sh.get('skillData', {}).get('storedUses') or 1)
            if 'Second Wind I' in supports.get('Shroud', ()):
                self.shroud_max *= value('second_wind_uses')
            self.shroud_cd = shroud_cooldown or sh['Cooldown']
        else:                          # a build without Shroud: never in Stealth from it
            self.shroud_max, self.shroud_cd = 0, shroud_cooldown
        self.shroud_uses = self.shroud_max
        self.shroud_ready_at = None
        self.shade_peak_at = {}
        self.kill_interval = kill_interval
        self.next_kill = kill_interval
        self.shroud_resets = 0
        self._stored_cache = {}
        self.trap_uses = None          # Shrapnel Trap throw uses (lazy init)
        self.trap_ready_at = None
        self.weapon_set = 1
        self.extra_lines = list(extra_lines)    # tree/item lines to add (testing, node valuation)
        self._init_darkness()
        self._init_build_lines()
        self._init_rage()
        self.high_alert_until = None
        # Grasp of Darkness / Engulfed in Darkness on the target
        self.engulfed_until = None
        self.explosions = 0
        self.impale_darkness = []       # (time, Darkness) gained from Impales (rate cap)
        self.enemies_hit = 1            # packs: Engulfed enemies each hit lands on (Impale Darkness per hit)
        self.immobilise_after = immobilise_after
        self.immobilised = False
        self.ambushes = 0
        self.darkness_consumed = 0.0
        # Bloodstalker (lazy init)
        self.bs_uses = None
        self.bs_ready_at = None
        self.prey_until = None
        self.dd_enemies_hit = dd_enemies_hit
        self.dd_damage = 0.0

    # --- time ----------------------------------------------------------------------------------
    def _poison_rate(self, t):
        """Damage per second from poisons active at time t, respecting per-skill stack limits."""
        rate = 0.0
        by_src = {}
        for src, dist, exp, kind, dur, w, done in self.poisons:
            if exp > t:
                if kind == 'necrotic':
                    rate += _dist_mean(dist) * w
                else:
                    by_src.setdefault(src, []).append(dist)
        for src, lst in by_src.items():
            lim = int(self.poison_limits.get(src, value('poison_stack_limit_default')))
            rate += _top_n_expected(lst, lim) if value('poison_strongest_stay') else sum(
                _dist_mean(d) for d in sorted(lst, key=_dist_mean, reverse=True)[:lim])
        return rate

    def _advance(self, dt):
        t0, t1 = self.t, self.t + dt
        cuts = sorted({t0, t1} | {p[2] for p in self.poisons if t0 < p[2] < t1}
                      | {e for _, e in self.withers if t0 < e < t1})
        for a, b in zip(cuts, cuts[1:]):
            self._lethal_venom_expiries(a + 1e-9)
            # Wither: increased damage over time taken per stack (1.0 tooltip)
            wf = 1 + value('wither_dot_taken_pct_per_stack') * self.wither_stacks(a + 1e-9) / 100
            r = self._poison_rate(a + 1e-9) * wf
            self.necrotic_damage += wf * (b - a) * sum(_dist_mean(p[1]) * p[5] for p in self.poisons
                                                       if p[3] == 'necrotic' and p[2] > a + 1e-9)
            if r:
                self.events.append((a, r * (b - a), 'poison'))
        self._decay_darkness(t0, t1)
        if self.bl.get('darkness_regen') and t1 > t0:
            self.t = t1
            self._gain_darkness(self.bl['darkness_regen'] * (t1 - t0))
            self.t = t0
        if self.bl.get('darkness_regen_crit') and t1 > t0:   # Grim Bargain: only while you have crit recently
            steps = max(1, int(math.ceil((t1 - t0) / 0.25)))
            dt = (t1 - t0) / steps
            for k in range(steps):
                self.t = t0 + (k + 1) * dt
                self._gain_darkness(self.bl['darkness_regen_crit'] * dt * (1 - self.no_crit_recently()))
            self.t = t0
        self.rage_seconds += self.rage * (t1 - t0)     # for the average Rage over the fight
        if hasattr(self, 'crit_log'):
            self.crit_q_seconds += self.no_crit_recently() * (t1 - t0)
        self._decay_rage(t0, t1)
        self.t = t1
        self._lethal_venom_expiries(self.t)
        self.poisons = [p for p in self.poisons if p[2] > self.t]
        while self.shroud_ready_at is not None and self.t >= self.shroud_ready_at:
            self.shroud_uses += 1
            self.shroud_ready_at = (self.shroud_ready_at + self.shroud_cd) if self.shroud_uses < self.shroud_max else None
        while self.bs_ready_at is not None and self.t >= self.bs_ready_at:
            self.bs_uses += 1
            self.bs_ready_at = (self.bs_ready_at + self.bs_cd) if self.bs_uses < self.bs_max else None
        self.shades = [e for e in self.shades if e > self.t]
        self.shards = [e for e in self.shards if e > self.t]

    def _init_darkness(self):
        """Darkness sources and modifiers, read from the build (PoB doesn't model Darkness)."""
        info = self.o.info()
        self.darkness = 0.0
        self.darkness_gained_at = None
        self.darkness_on_stealth = {}      # skill -> Darkness gained when it puts you in Stealth
        for sk in info['skills']:
            for sup in sk.get('supports') or []:
                stats = sup.get('stats') or {}   # an empty Lua table arrives as []
                n = stats.get('support_enter_shadow_gain_darkness_on_entering_stealth') if isinstance(stats, dict) else None
                if n:
                    self.darkness_on_stealth[sk['name']] = self.darkness_on_stealth.get(sk['name'], 0) + n
        flat_max, inc_max, count_as, global_stealth = 0, 0, 0, 0
        self.darkness_lines, self.darkness_ignored = [], []
        for ln in info['lines'] + [{'src': 'extra', 'name': 'extra', 'line': x} for x in self.extra_lines]:
            t = ln['line']
            if 'arkness' not in t:
                continue
            m, m2, m3, m4 = (re.search(rx, t) for rx in self.DARKNESS_LINES.values())
            if m:
                flat_max += int(m.group(1))
            elif m2:
                inc_max += int(m2.group(1)) * (1 if m2.group(2) == 'increased' else -1)
            elif m3:
                count_as += int(m3.group(1)) * (1 if m3.group(2) == 'increased' else -1)
            elif m4:
                global_stealth += int(m4.group(1))
            else:
                self.darkness_ignored.append('%s: %s' % (ln['name'], t))
                continue
            self.darkness_lines.append('%s: %s' % (ln['name'], t))
        self.darkness_max = math.floor((value('darkness_max') + flat_max) * (1 + inc_max / 100))
        self.darkness_count_as_pct = count_as
        self.darkness_on_stealth_global = global_stealth

    DARKNESS_LINES = {   # Darkness lines the simulator reads (PoB ignores them), in the order _init_darkness uses
        'flat_max': r'^\+(\d+) to Maximum Darkness$',
        'inc_max': r'^(\d+)% (increased|reduced) maximum Darkness$',
        'count_as': r'^(?:Ambushing )?Skills that consume Darkness count as consuming (\d+)% (increased|reduced) amount of Darkness$',
        'stealth_gain': r'^Gain (\d+) Darkness when you enter Stealth$',
    }

    @classmethod
    def reads_line(cls, line):
        """Whether the simulator itself models this tree/item line (beyond what PoB computes per hit)."""
        return any(re.search(rx, line) for rx in cls.DARKNESS_LINES.values()) or \
            any(re.search(rx, line) for _, rx, _ in cls.BUILD_LINES)

    BUILD_LINES = [   # (key, regex, how to combine numbers) - lines PoB ignores that the simulator models
        ('shade_limit', r'^\+(\d+) to Shade Limit$', 'sum'),
        ('shade_duration_inc', r'^(\d+)% increased Shade duration$', 'sum'),
        ('spectral_shades', r'^Your Shades are Spectral$', 'flag'),
        ('max_impales', r'^You can apply \+(\d+) Maximum Impales on targets$', 'sum'),
        ('torturer', r'^(\d+)% increased Impale Magnitude per Impale you have extracted in the past 8 seconds, up to (\d+)%$', 'pair'),
        ('festering', r'^(\d+)% increased Magnitude of Poison you inflict per Impale on target$', 'sum'),
        ('commandments', r'^(\d+)% Increased Chaos Damage per Darkness spent in the last 8 seconds up to (\d+)%$', 'pair'),
        ('remnant_collect_all', r'^Collect all Remnants in your Presence when Stealth breaks$', 'flag'),
        ('remnant_extra_chance', r'^(\d+)% chance to create an additional Remnant$', 'sum'),
        ('remnant_twice_chance', r'^(\d+)% chance for Remnants you create to grant their effects twice$', 'sum'),
        ('darkness_regen', r'^Regenerate (\d+) Darkness per second$', 'sum'),
        ('darkness_regen_crit', r'^Regenerate (\d+) Darkness per second if you have dealt a Critical Hit Recently$', 'sum'),
        ('remnant_effect', r'^Remnants you create have (\d+)% increased effect$', 'sum'),
        ('wither_ambush', r'^(\d+)% chance to Wither on Hit for (\d+) seconds with Ambushing Dagger Skills$', 'pair'),
        ('haunt', r'^Enemies within (\d+) metres of your Shades are Haunted$', 'flag'),
        ('necrosectomy', r'^(\d+)% increased Impale Magnitude per Necrotic Poison on target, up to a maximum of (\d+)%$', 'pair'),
        ('instilled', r'^(\d+)% chance to Wither on Hit for (\d+) seconds per Necrotic Poison on targets$', 'pair'),
        ('lv_one_regular', r'^Cannot inflict non-Necrotic Poison on targets already inflicted with non-Necrotic Poison$', 'flag'),
        ('lv_reinflict', r'^Non-Necrotic Poison you inflict has (\d+)% chance to be re-inflicted as Necrotic Poison after '
                         r'expiring, with an unscalable duration of (\d+) seconds$', 'pair'),
    ]

    def _init_build_lines(self):
        """Mechanics PoB ignores, read from the build's tree/item lines (and extra_lines)."""
        info = self.o.info()
        self.bl = {}
        self.build_lines_used = []
        for ln in [x['line'] for x in info['lines']] + self.extra_lines:
            for key, rx, how in self.BUILD_LINES:
                m = re.search(rx, ln)
                if not m:
                    continue
                self.build_lines_used.append(ln)
                if how == 'flag':
                    self.bl[key] = True
                elif how == 'sum':
                    self.bl[key] = self.bl.get(key, 0) + int(m.group(1))
                else:   # (per unit, cap): per-unit values add up, the cap is the largest
                    a, b = self.bl.get(key, (0, 0))
                    self.bl[key] = (a + int(m.group(1)), max(b, int(m.group(2))))
        self.extracted_at = []       # Torturer's Thrill
        self.darkness_spent = []     # Commandments of Silence: (time, Darkness)
        self.withers = []            # (expected stacks, expiry)
        self.chance_triggers = {}    # chance-based effect -> expected number of triggers
        self.crit_log = []           # (time, crit chance of a hit) for "Critical Hit Recently"
        self.crit_q_seconds = 0.0    # for the average chance of "no crit recently" over the fight

    def no_crit_recently(self):
        """Chance you have NOT dealt a Critical Hit in the past 4 s, from every hit's crit chance."""
        self.crit_log = [(t, p) for t, p in self.crit_log if t > self.t - value('recently_s')]
        q = 1.0
        for _, p in self.crit_log:
            q *= 1 - p
        return q

    def _q(self, skill, stat_set=None, **cfg):
        """PoB lookup with conditions that hold only part of the time as probabilities: "Critical Hit Recently"
        (from the hits in the past 4 s) and "on Full Life" (rule full_life_pct). PoB's results for each combination
        are blended by its probability."""
        crit = 1 - self.no_crit_recently() if value('crit_recently_tracked') else 0.0
        full = value('full_life_pct') / 100
        combos = []
        for c, pc in ((True, crit), (False, 1 - crit)):
            for f, pf in ((True, full), (False, 1 - full)):
                if pc * pf >= 0.005:
                    combos.append((pc * pf, dict(conditionCritRecently=c, conditionFullLife=f)))
        tot = sum(w for w, _ in combos)
        res = [(w / tot, self.o.query(skill, stat_set, **{k: v for k, v in x.items() if v}, **cfg)) for w, x in combos]
        if len(res) == 1:
            return res[0][1]
        return Result(_blend_many(res))

    def regular_poisons(self):
        return [p for p in self.poisons if p[3] == 'regular' and p[2] > self.t]

    def necrotic_stacks(self):
        """Expected number of Necrotic Poisons on the target."""
        return sum(p[5] for p in self.poisons if p[3] == 'necrotic' and p[2] > self.t)

    def _convert_regular(self, refresh=True):
        """Viper's Bite: every regular poison on the target (also those beyond the stack limit) becomes Necrotic, at
        the same strength, with its duration refreshed."""
        n = 0
        live = [p for p in self.poisons if p[3] == 'regular' and p[2] > self.t]
        if not value('vipers_bite_converts_all'):      # only the poisons that deal damage (strongest N per skill)
            keep = []
            for src in {p[0] for p in live}:
                lim = int(self.poison_limits.get(src, value('poison_stack_limit_default')))
                keep += sorted((p for p in live if p[0] == src), key=lambda p: _dist_mean(p[1]), reverse=True)[:lim]
            live = keep
        for p in live:
            p[3] = 'necrotic'
            if refresh and value('converted_poison_duration_refreshed'):
                p[2] = self.t + p[4]
            n += 1
        return n

    def _lethal_venom_expiries(self, t):
        """Lethal Venom: a regular poison that expires comes back as Necrotic (expected value: weight = chance) for a
        fixed duration at the same strength."""
        if 'lv_reinflict' not in self.bl:
            return
        pct, secs = self.bl['lv_reinflict']
        for p in list(self.poisons):
            if p[3] == 'regular' and not p[6] and p[2] <= t:
                p[6] = True
                # same strength for the fixed duration, or (rule off) the same total damage spread over it
                w = 1.0 if value('lethal_venom_same_strength') else (p[4] / secs if secs else 0)
                self.poisons.append([p[0], p[1], p[2] + secs, 'necrotic', secs, p[5] * pct / 100 * w, True])
                self._chance('Lethal Venom re-inflict (%d%%)' % pct, pct / 100)

    def _chance(self, name, p):
        self.chance_triggers[name] = self.chance_triggers.get(name, 0.0) + p

    def wither_stacks(self, t=None):
        t = self.t if t is None else t
        return min(value('wither_max_stacks'), sum(w for w, e in self.withers if e > t))

    def _custom_mods(self, by_shade=False):
        """PoB modifier lines for state-dependent effects PoB can't track itself (passed as config customMods)."""
        mods = []
        if 'torturer' in self.bl:
            per, cap = self.bl['torturer']
            n = sum(1 for x in self.extracted_at if x > self.t - 8.0)
            if n:
                mods.append('%d%% increased Impale Magnitude' % min(cap, per * n))
        if 'necrosectomy' in self.bl:
            per, cap = self.bl['necrosectomy']
            n = self.necrotic_stacks() if hasattr(self, 'poisons') else 0
            if int(per * n):
                mods.append('%d%% increased Impale Magnitude' % min(cap, int(per * n)))
        if 'festering' in self.bl and self.impales:
            mods.append('%d%% increased Magnitude of Poison you inflict' % (self.bl['festering'] * len(self.impales)))
        if 'commandments' in self.bl:
            per, cap = self.bl['commandments']
            spent = sum(d for x, d in self.darkness_spent if x > self.t - 8.0)
            if int(spent):
                mods.append('%d%% increased Chaos Damage' % min(cap, int(per * spent)))
        if by_shade and self.bl.get('spectral_shades') and value('spectral_shade_conversion'):
            mods.append('100% of Physical Damage Converted to Chaos Damage')
        # extra lines (node valuation) go to PoB too; like tree lines, PoB skips lines it only partly parses
        return '\n'.join(self.extra_lines + mods)

    def _gain_darkness(self, n):
        if n:
            self.darkness = min(self.darkness_max, self.darkness + n)
            self.darkness_gained_at = self.t
            if value('rage_darkness_share_bar'):   # the bar is full: gaining Darkness pushes Rage out
                self.rage = max(0.0, min(self.rage, self.darkness_max - self.darkness))

    # --- Rage (PoB applies its damage: 1% more Attack damage per Rage, via multiplierRage) ---------
    def _init_rage(self):
        info = self.o.info()
        self.rage = 0.0
        self.rage_gained_at = None
        self.rage_on_hit = {}            # skill -> Rage per melee hit (Rage I: gain_x_rage_on_melee_hit)
        for sk in info['skills']:
            for sup in sk.get('supports') or []:
                stats = sup.get('stats') or {}
                n = stats.get('gain_x_rage_on_melee_hit') if isinstance(stats, dict) else None
                if n:
                    self.rage_on_hit[sk['name']] = self.rage_on_hit.get(sk['name'], 0) + n
        # supports that add poison stacks (Escalating Poison: number_of_additional_poison_stacks) raise that skill's limit
        for sk in info['skills']:
            extra = sum((sup.get('stats') or {}).get('number_of_additional_poison_stacks', 0)
                        for sup in sk.get('supports') or [] if isinstance(sup.get('stats'), dict))
            if extra and sk.get('enabled', True):
                base = self.poison_limits.get(sk['name'], value('poison_stack_limit_default'))
                self.poison_limits[sk['name']] = base + extra
        if RULES['rage_max']['status'] == 'override':       # --rule rage_max=0 turns Rage off
            self.rage_max = value('rage_max')
        else:
            any_skill = 'Shroud' if 'Shroud' in self.skills else info['skills'][0]['name']   # a player stat: any skill
            self.rage_max = (self.o.query(any_skill, **self._static_cfg()).get('MaximumRage') or value('rage_max')) if self.rage_on_hit else 0
        self.rage_peak = 0.0
        self.rage_seconds = 0.0

    def rage_summary(self):
        if not self.rage_max:
            return 'Rage: no Rage source in the build'
        return ('Rage: max %d, %s per melee hit; 1%% more Attack damage per Rage (PoB); shares one bar with Darkness '
                '(combined max %d); lost at %d/s after %d s without gaining any') % (
            self.rage_max, ', '.join('%s %d' % kv for kv in self.rage_on_hit.items()), self.darkness_max,
            value('rage_decay_per_s'), value('rage_decay_delay_s'))

    def _gain_rage(self, n):
        if n and self.rage_max:
            self.rage = min(self.rage_max, self.rage + n)
            self.rage_gained_at = self.t
            if value('rage_darkness_share_bar'):   # the bar is full: gaining Rage pushes Darkness out
                self.darkness = max(0.0, min(self.darkness, self.darkness_max - self.rage))
            self.rage_peak = max(self.rage_peak, self.rage)

    def _decay_rage(self, t0, t1):
        if not self.rage or self.rage_gained_at is None:
            return
        start = max(t0, self.rage_gained_at + value('rage_decay_delay_s'))
        if t1 > start:
            self.rage = max(0.0, self.rage - (t1 - start) * value('rage_decay_per_s'))

    def high_alert(self):
        return self.high_alert_until is not None and self.t < self.high_alert_until

    def _decay_darkness(self, t0, t1):
        if not self.darkness or self.darkness_gained_at is None:
            return
        start = max(t0, self.darkness_gained_at + value('darkness_decay_delay_s'))
        if t1 > start:
            self.darkness = max(0.0, self.darkness - (t1 - start) * value('darkness_decay_per_s'))

    def _enter_stealth(self, skill):
        self.stealth = True
        if value('high_alert_on_entering_stealth'):
            self.high_alert_until = self.t + value('high_alert_duration_s')
        self._gain_darkness(self.darkness_on_stealth.get(skill, 0) + self.darkness_on_stealth_global)

    def _ambush_darkness(self):
        """An Ambushing use consumes Darkness. Returns (Darkness it counts as consuming, more-damage multiplier)."""
        if not value('ambush_consumes_all_darkness') or not self.darkness:
            return 0.0, 1.0
        counted = self.darkness * (1 + self.darkness_count_as_pct / 100)
        self.darkness = 0.0
        self.darkness_consumed += counted
        self.darkness_spent.append((self.t, counted))
        return counted, 1 + value('darkness_more_damage_per_point_pct') * counted / 100

    @staticmethod
    def _dk_note(counted, more):
        return '; Darkness %.1f consumed (+%.1f%%)' % (counted, (more - 1) * 100) if counted else ''

    def darkness_summary(self):
        return ('Darkness: max %d; gained on entering Stealth: %s; %d per Remnant (%d%% picked up); %d per Impale on an '
                'Engulfed target (max %d/s); counts as consuming %+d%%; %d%% more damage per point') % (
            self.darkness_max, ', '.join('%s %d' % kv for kv in self.darkness_on_stealth.items()) or 'none',
            value('remnant_darkness'), value('remnant_pickup_pct'), value('darkness_per_impale_on_engulfed'),
            value('darkness_from_impale_cap_per_s'), self.darkness_count_as_pct, value('darkness_more_damage_per_point_pct'))

    def _kills(self):
        while self.next_kill is not None and self.t >= self.next_kill:
            self.next_kill += self.kill_interval
            self._on_kill()

    def kill(self, fresh_target=True):
        """The current target dies now (policy-driven kills, e.g. "every Blade of Night Ambush kills"). fresh_target:
        the next target is a new enemy without Impales, poisons, Wither or Engulf (player-side state stays)."""
        self._on_kill()
        if fresh_target:
            self.impales = []
            self.poisons = []
            self.withers = []
            self.engulfed_until = None

    def _on_kill(self):
        """One kill: Shroud / Bloodstalker use regained, Engulfed explodes, Prey and Death's Dagger."""
        if value('shroud_reset_on_kill') and self.shroud_uses == 0 and not self.stealth:
            self.shroud_uses = 1
            self.shroud_resets += 1
            self._record('(kill)', 0, 'Shroud use regained')
        if self.bs_uses == 0 and not self.stealth:   # same reset rule (Bloodstalker stat data)
            self.bs_uses = 1
            self._record('(kill)', 0, 'Bloodstalker use regained')
        if self.engulfed():
            # the killed enemy was Engulfed: it explodes; the rest of the pack stays Engulfed
            self._explode('kill', consume=False)
        if self.prey_until is not None and value('prey_dies_at_next_kill'):
            if self.t <= self.prey_until:
                dd = self.o.query("Death's Dagger", **self._cfg(False)).per_use * self.dd_enemies_hit
                self.dd_damage += dd
                self.area_damage += dd
                self._record("Death's Dagger", 0, 'Prey killed: %.0f to %d other enemies (area)' % (dd, self.dd_enemies_hit))
            self.prey_until = None

    # --- state helpers -------------------------------------------------------------------------
    def _add_shade(self):
        self.shades = [e for e in self.shades if e > self.t]
        if len(self.shades) >= value('shade_limit') + self.bl.get('shade_limit', 0):
            self.shades.sort()
            self.shades.pop(0)
        self.shades.append(self.t + value('shade_lifetime_s') * (1 + self.bl.get('shade_duration_inc', 0) / 100))
        self.shade_peak_at.setdefault(len(self.shades), round(self.t, 3))

    def active_shades(self):
        return [e for e in self.shades if e > self.t]

    def _static_cfg(self):
        """Config for lookups of fixed skill data (cooldowns, uses): just the extra lines."""
        return {'customMods': '\n'.join(self.extra_lines)} if self.extra_lines else {}

    def _cfg(self, ambushing=False, by_shade=False):
        extra = {}
        cm = self._custom_mods(by_shade) if hasattr(self, 'bl') else ''
        if cm:
            extra['customMods'] = cm
        return dict(extra, conditionAmbushing=ambushing, conditionInStealth=ambushing,
                    jaggedEdgeShards=len(self.shards), impaleUptime=0,
                    multiplierRage=int(self.rage), conditionEnemyHighAlert=self.high_alert(),
                    conditionEnemyPoisoned=any(p[2] > self.t for p in getattr(self, 'poisons', ())),
                    conditionExtractedImpalePast8Sec=self.last_extract is not None and self.t - self.last_extract <= WEAK_POINTS_WINDOW,
                    conditionInflictedDamagingAilmentPast8Sec=self.last_ailment is not None and self.t - self.last_ailment <= WEAK_POINTS_WINDOW)

    def _stored_per_impale(self, skill, stat_set=None, ambushing=False):
        """Damage one Impale from this skill stores (PoB's Impale source calculation, before mitigation), in the
        current state (Rage, High Alert, Weak Points, Ambush): the Impale stores part of the hit as it was dealt."""
        cfg = self._cfg(ambushing)
        k = (skill, stat_set, round(self.no_crit_recently(), 2)) + tuple(sorted(cfg.items()))
        if k not in self._stored_cache:
            r = self._q(skill, stat_set, impaleSourceSkill='', **cfg)
            w = r.get('ImpaleSourceWeight') or 0
            self._stored_cache[k] = (r['ImpaleSourceDamage'] / w) if w else 0.0
        return self._stored_cache[k]

    def _spectral_stored(self):
        """Ethereal Knives [Stealth] 'Impales targets as though Hitting': scale the Standard set's stored Impale by
        the stat sets' base multipliers, minus the Standard set's own more Impale magnitude (Stealth has none)."""
        r = self.o.query('Ethereal Knives', 'Standard', impaleUptime=0)
        mult = r['statSetBaseMultipliers']
        return self._stored_per_impale('Ethereal Knives', 'Standard') * mult['Stealth'] / mult['Standard'] \
            / (1 + value('ek_standard_more_impale_magnitude_pct') / 100)

    def _add_dmg(self, amount, source):
        if amount:
            self.events.append((self.t, amount, source))

    # --- the hit pipeline ----------------------------------------------------------------------
    def _hits(self, skill, stat_set=None, ambushing=False, factor=1.0, count=None, melee=None, impales_per_hit=1, more=1.0,
              by_shade=False):
        """One use of `skill`: every individual hit applies or extracts Impales and can poison.
        factor scales hit damage (Shade echoes); more = a more-damage multiplier PoB doesn't know about (Darkness):
        it scales the hit, the Impale it stores and its poison. count overrides hits per use. by_shade: a Shade's
        own hit (Shadow Assault dashes), for Rage on hit. Every hit uses the state at the start of the use.
        Returns (result, damage)."""
        r = self._q(skill, stat_set, **self._cfg(ambushing, by_shade))
        hands = [h['AverageDamage'] for h in (r.get('mainHand'), r.get('offHand')) if h and h.get('AverageDamage') is not None]
        mean_hand = sum(hands) / len(hands) if hands else r.per_use
        if count is None:
            count = max(1, round(r.per_use / mean_hand)) if mean_hand else 1
        per_hit = (hands if (count == len(hands) and count > 1) else [mean_hand] * count)
        types = set(r.get('skillTypes') or [])
        stored_base = self._stored_per_impale(skill, stat_set, ambushing)
        impaling = stored_base > 0
        rage_gain = self.rage_on_hit.get(skill, 0) if ('Melee' in types and (not by_shade or value('shade_hits_grant_rage'))) else 0
        total = 0.0
        pois_hands = [h for h in (r.get('mainHand'), r.get('offHand')) if h and h.get('PoisonPerSourceDPS')]
        hit_i = 0
        for dmg in per_hit:
            dmg *= factor * more
            total += dmg
            self._add_dmg(dmg, skill)
            if impaling:
                stored = stored_base * (factor if value('echo_impales_scaled') else 1) * more
                for _ in range(impales_per_hit):
                    self._apply_impale(stored, spectral=False)
            elif 'Attack' in types and 'Hit' in types:
                total += self._extract(melee if melee is not None else ('Melee' in types))
            if (r.get('PoisonChance') or 0) > 0:
                haunt = 1 + value('haunted_more_dot_pct') / 100 if (self.bl.get('haunt') and self.active_shades()) else 1.0
                hand = pois_hands[hit_i % len(pois_hands)] if pois_hands else None
                if not ('lv_one_regular' in self.bl and self.regular_poisons()):   # Lethal Venom: one regular at a time
                    dur = r.get('PoisonDuration') or 0
                    self.poisons.append([skill, _poison_dist(r, hand, factor * more * haunt), self.t + dur, 'regular',
                                         dur, 1.0, False])
                self.last_ailment = self.t
            if 'instilled' in self.bl and 'Attack' in types:
                per, dur = self.bl['instilled']
                pw = min(1.0, per / 100 * self.necrotic_stacks())
                if pw > 0:
                    self.withers.append((pw, self.t + dur))
                    self._chance('Wither per Necrotic Poison (Instilled Venom)', pw)
            hit_i += 1
            self._gain_rage(rage_gain)
            if ambushing and 'wither_ambush' in self.bl and 'Attack' in types:   # Ambushing Dagger skills (all ours)
                p, dur = self.bl['wither_ambush']
                self.withers.append((min(p, 100) / 100, self.t + dur))
                self._chance('Wither on Ambushing hit (%d%%)' % p, min(p, 100) / 100)
        pc = (r.get('CritChance') or 0) / 100 * (r.get('HitChance') or 100) / 100
        self.crit_log.extend([(self.t, pc)] * len(per_hit))
        return r, total

    def _apply_impale(self, stored, spectral):
        self.impales.append((stored, spectral))
        if self.engulfed():
            self.impale_darkness = [x for x in self.impale_darkness if x[0] > self.t - 1.0]
            room = value('darkness_from_impale_cap_per_s') - sum(n for _, n in self.impale_darkness)
            n = min(room, value('darkness_per_impale_on_engulfed') * self.enemies_hit)
            if n > 0:
                self.impale_darkness.append((self.t, n))
                self._gain_darkness(n)
        if len(self.impales) > value('impale_max_stacks') + self.bl.get('max_impales', 0):
            self.impales.sort()
            self.impales.pop(0)  # weakest drops (assumed)

    def _extract(self, melee):
        """Extract the strongest Impale: its stored damage is dealt (Spectral: plus 60% as area damage)."""
        if not self.impales:
            return 0.0
        self.impales.sort()
        stored, spectral = self.impales.pop()
        self._add_dmg(stored, 'Impale (spectral)' if spectral else 'Impale')
        if spectral:
            self.area_damage += stored * value('spectral_impale_area_pct') / 100
        self.extractions += 1
        self.extracted_at.append(self.t)
        self.last_extract = self.t
        if value('jagged_edge_shard_per_extraction') and self.shard_cap > 0:   # no Jagged Edge: no shards
            self.shards = [e for e in self.shards if e > self.t]
            if len(self.shards) >= self.shard_cap:
                self.shards.sort()
                self.shards.pop(0)
            self.shards.append(self.t + JE_SHARD_DURATION)
        return stored

    def _record(self, action, dmg, note=''):
        if self.rage_max:
            note = (note + '; ' if note else '') + 'Rage %d' % self.rage
        self.log.append((round(self.t, 3), action, round(dmg, 1), len(self.active_shades()), note))

    def _echoes(self, fn, shades=None):
        """Shades echo a melee Ambush attack (whole attack, incl. triggered hits) at reduced damage.
        shades: the Shades that echo (default: all active)."""
        if not value('shade_echo_melee_ambush'):
            return 0.0
        f = 1 - value('shade_echo_less_damage_pct') / 100
        return sum(fn(f) for _ in (self.active_shades() if shades is None else shades))

    # --- Grasp of Darkness ---------------------------------------------------------------------
    def engulfed(self):
        return self.engulfed_until is not None and self.t < self.engulfed_until

    def _engulf(self):
        """Blade of Night hits trigger Grasp of Darkness: Engulfed in Darkness (no damage until it explodes)."""
        dur = self.o.query('Grasp of Darkness', **self._static_cfg()).get('Duration') or 6.0
        self.engulfed_until = self.t + dur

    def _explode(self, why, consume=True):
        """Engulfed target explodes (kill / Immobilise / consumed): a Grasp of Darkness hit + a Darkness remnant."""
        if not (value('engulf_explosion') and self.engulfed()):
            return 0.0
        if consume:
            self.engulfed_until = None
        amb = value('grasp_explosion_ambushing') and why.startswith('ambush')
        r, dmg = self._hits('Grasp of Darkness', ambushing=amb, count=1)
        pickup = 100 if self.bl.get('remnant_collect_all') else value('remnant_pickup_pct')
        extra = self.bl.get('remnant_extra_chance', 0) / 100
        twice = self.bl.get('remnant_twice_chance', 0) / 100
        if extra:
            self._chance('additional Remnant (%d%%)' % (extra * 100), extra)
        if twice:
            self._chance('Remnant effects twice (%d%%)' % (twice * 100), twice)
        eff = 1 + self.bl.get('remnant_effect', 0) / 100
        self._gain_darkness(value('remnant_darkness') * eff * pickup / 100 * (1 + extra) * (1 + twice))
        self.explosions += 1
        self._record('  Engulf explosion', dmg, '%s; remnant -> Darkness %.1f' % (why, self.darkness))
        return dmg

    def _after_ambush(self):
        """Every Ambush ends here. Boss fights: one Immobilise (heavy stun) right after the first Ambush at or after
        immobilise_after."""
        self.ambushes += 1
        if self.immobilise_after is not None and not self.immobilised and self.t >= self.immobilise_after \
                and value('boss_immobilised_once'):
            self.immobilised = True
            dmg = self._explode('Immobilised')
            self._record('(boss Immobilised)', dmg, 'Engulfed explosion' if dmg else 'not Engulfed: no explosion')

    # --- actions -------------------------------------------------------------------------------
    def can_shroud(self):
        return self.shroud_uses > 0

    def shroud(self):
        assert self.can_shroud()
        r, dmg = self._hits('Shroud') if value('shroud_hits_target') else (self.o.query('Shroud', **self._cfg(False)), 0.0)
        self.shroud_uses -= 1
        if self.shroud_ready_at is None:
            self.shroud_ready_at = self.t + self.shroud_cd
        if value('shroud_creates_shade'):
            self._add_shade()
        self._enter_stealth('Shroud')
        self._record('Shroud', dmg, 'stealth, shade (uses left %d); Darkness %.0f' % (self.shroud_uses, self.darkness))
        self._advance(r.use_time)

    def ethereal_knives(self, swap_time=0.0):
        """From Stealth: Spectral Impales, no damage, Stealth kept. Otherwise: knives hit and Impale."""
        self._swap_to(1, swap_time)
        if self.stealth:
            self.stealth = value('ek_stealth_keeps_stealth')
            r = self.o.query('Ethereal Knives', 'Stealth', **self._cfg(False))
            stored = self._spectral_stored()
            for _ in range(self.knives_hitting):
                self._apply_impale(stored, spectral=True)
            self._record('Ethereal Knives (Stealth)', 0, '%d Spectral Impales of %.0f; Impales on target: %d' % (
                self.knives_hitting, stored, len(self.impales)))
        else:
            r, dmg = self._hits('Ethereal Knives', 'Standard', count=self.knives_hitting)
            self._record('Ethereal Knives', dmg, '%d knives hit; Impales on target: %d' % (self.knives_hitting, len(self.impales)))
        self._advance(r.use_time)

    def viper_strike(self, swap_time=0.0):
        self._swap_to(1, swap_time)
        ambush = self.stealth
        self.stealth = False
        before = self.extractions
        dk, more = self._ambush_darkness() if ambush else (0.0, 1.0)
        more_all = more if value('darkness_whole_ambush') else 1.0

        def one(factor, m_first):
            sh = factor < 1      # Shade echo
            r, d = self._hits('Viper Strike', ambushing=ambush, factor=factor, more=m_first, by_shade=sh)
            if ambush and value('viper_ambush_dashes_and_bursts'):
                d += self._hits('Virulent Burst', ambushing=ambush, factor=factor, more=more_all, by_shade=sh)[1]
            elif self.empowered_bursts > 0:
                d += self._hits('Virulent Burst', factor=factor, by_shade=sh)[1]
            return r, d
        r, dmg = one(1.0, more)
        if self.empowered_bursts > 0 and not ambush:
            self.empowered_bursts -= 1
        if ambush:
            dmg += self._echoes(lambda f: one(f, more_all)[1])
            self.empowered_bursts = value('viper_empowered_attacks')
            self._after_ambush()
        self._record('Viper Strike' + (' (Ambush)' if ambush else ''), dmg, '%d Impales extracted, %d left; shards %d%s%s' % (
            self.extractions - before, len(self.impales), len(self.shards),
            '; empowers next %d melee attacks' % self.empowered_bursts if ambush else '', self._dk_note(dk, more)))
        self._advance(r.use_time)

    def vipers_bite(self, swap_time=0.0):
        """Melee strike (both daggers). If the target is Poisoned, every regular poison on it becomes Necrotic with its
        duration refreshed. From Stealth an Ambush (Darkness, Shade echoes). Uses an empowered attack (Virulent Burst)."""
        self._swap_to(1, swap_time)
        ambush = self.stealth
        self.stealth = False
        dk, more = self._ambush_darkness() if ambush else (0.0, 1.0)
        more_all = more if value('darkness_whole_ambush') else 1.0
        converted = self._convert_regular()
        r, dmg = self._hits("Viper's Bite", ambushing=ambush, more=more)
        if self.empowered_bursts > 0:
            dmg += self._hits('Virulent Burst', ambushing=ambush, more=more_all)[1]
            self.empowered_bursts -= 1
        if ambush:
            dmg += self._echoes(lambda f: self._hits("Viper's Bite", ambushing=True, factor=f, more=more_all,
                                                     by_shade=True)[1])
            self._after_ambush()
        if value('vipers_bite_serpent_on_boss'):
            dmg += self._hits("Viper's Bite", 'Serpent', ambushing=ambush, more=more_all)[1]
            self._convert_regular(refresh=False)
        self._record("Viper's Bite" + (' (Ambush)' if ambush else ''), dmg, '%d poisons -> Necrotic; Necrotic on target %.1f%s' % (
            converted, self.necrotic_stacks(), self._dk_note(dk, more)))
        self._advance(r.use_time)

    def cobra_lash(self, swap_time=0.0):
        """Projectile. A hit on a Poisoned target replaces its regular poison with Necrotic Poison based on Cobra
        Lash's own damage (one per hit). From Stealth an Ambush (Darkness; no Shade echoes: not melee)."""
        self._swap_to(1, swap_time)
        ambush = self.stealth
        self.stealth = False
        dk, more = self._ambush_darkness() if ambush else (0.0, 1.0)
        poisoned = any(p[2] > self.t for p in self.poisons)
        r, dmg = self._hits('Cobra Lash', ambushing=ambush, more=more)
        replaced = 0
        if poisoned:
            replaced = len(self.regular_poisons()) if value('cobra_lash_replaces') else 0
            if value('cobra_lash_replaces'):
                self.poisons = [p for p in self.poisons if not (p[3] == 'regular' and p[2] > self.t)]
            cfg = self._cfg(ambushing=ambush)
            cfg['customMods'] = '\n'.join(x for x in (cfg.get('customMods', ''), '100% chance to Poison on Hit') if x)
            rp = self._q('Cobra Lash', **cfg)
            hands = [h for h in (rp.get('mainHand'), rp.get('offHand')) if h and h.get('PoisonPerSourceDPS')]
            hits = max(1, round(rp.per_use / (sum(h['AverageDamage'] for h in hands) / len(hands)))) if hands else 1
            for i in range(hits):
                dur = rp.get('PoisonDuration') or 0
                self.poisons.append(['Cobra Lash', _poison_dist(rp, hands[i % len(hands)] if hands else None, more),
                                     self.t + dur, 'necrotic', dur, 1.0, True])
        if ambush:
            self._after_ambush()
        self._record('Cobra Lash' + (' (Ambush)' if ambush else ''), dmg, '%s; Necrotic on target %.1f%s' % (
            'replaced %d regular poisons' % replaced if poisoned else 'target not poisoned: no Necrotic',
            self.necrotic_stacks(), self._dk_note(dk, more)))
        self._advance(r.use_time)

    def _swap_to(self, ws, swap_time):
        if self.weapon_set != ws:
            self.weapon_set = ws
            if swap_time:
                self._advance(swap_time)

    def whirling_blades(self, blades_hitting, swap_time=0.0):
        """blades_hitting: blades that hit the target out of a normal volley. From Stealth (Ambush) the consumed
        Darkness adds projectiles; the same share of those is assumed to hit."""
        self._swap_to(1, swap_time)
        ambush = self.stealth
        self.stealth = False
        dk, more = self._ambush_darkness() if ambush else (0.0, 1.0)
        n = blades_hitting
        if dk:
            per = value('wb_projectiles_per_darkness')
            extra = math.floor(dk if value('count_as_consuming_affects_projectiles') else dk / (1 + self.darkness_count_as_pct / 100)) * per
            base = self.o.query('Whirling Blades', **self._static_cfg()).get('ProjectileCount') or 20
            n = blades_hitting + round(extra * blades_hitting / base)
        r, dmg = self._hits('Whirling Blades', ambushing=ambush, count=n, more=more)
        if ambush:
            self._after_ambush()
        self._record('Whirling Blades' + (' (Ambush)' if ambush else ''), dmg, '%d blades hit; Impales on target: %d%s' % (
            n, len(self.impales), self._dk_note(dk, more)))
        self._advance(r.use_time)

    def can_trap(self):
        if self.trap_uses is None:
            th = self.o.query('id:ShrapnelTrapThrowPlayer', **self._static_cfg())
            self.trap_max = int(th['skillData'].get('storedUses') or 1)
            self.trap_cd = th['skillData'].get('cooldown') or th.get('Cooldown') or 0
            self.trap_uses = self.trap_max
        while self.trap_ready_at is not None and self.t >= self.trap_ready_at:
            self.trap_uses += 1
            self.trap_ready_at = (self.trap_ready_at + self.trap_cd) if self.trap_uses < self.trap_max else None
        return self.trap_uses > 0

    def shrapnel_trap(self, swap_time):
        """Throw Shrapnel Trap (swap weapon on weapon set 2); assumed to trigger on the boss right away."""
        assert self.can_trap()
        self._swap_to(2, swap_time)
        th = self.o.query('id:ShrapnelTrapThrowPlayer')
        if not value('traps_keep_stealth'):
            self.stealth = False
        self.trap_uses -= 1
        if self.trap_ready_at is None:
            self.trap_ready_at = self.t + self.trap_cd
        r, dmg = self._hits('id:ShrapnelTrapPlayer', count=1, impales_per_hit=value('shrapnel_impales_per_hit'))
        self._record('Shrapnel Trap', dmg, '%d Impales; on target: %d' % (value('shrapnel_impales_per_hit'), len(self.impales)))
        self._advance(th.use_time)

    def blade_of_night(self, swap_time=0.0):
        """Normal Strikes, or from Stealth the Ambushing stat set (echoed by Shades).
        Grasp of Darkness (triggered on hit) is not modelled yet."""
        self._swap_to(1, swap_time)
        ambush = self.stealth
        self.stealth = False
        before = self.extractions
        stat_set = 'Ambushing' if ambush else 'Normal Strikes'
        dk, more = self._ambush_darkness() if ambush else (0.0, 1.0)
        more_all = more if value('darkness_whole_ambush') else 1.0
        r, dmg = self._hits('Blade of Night', stat_set, ambushing=ambush, more=more)
        self._engulf()
        if ambush:
            dmg += self._echoes(lambda f: self._hits('Blade of Night', stat_set, ambushing=True, factor=f, more=more_all, by_shade=True)[1])
            self._after_ambush()
        if self.empowered_bursts > 0:
            dmg += self._hits('Virulent Burst')[1]
            self.empowered_bursts -= 1
        self._record('Blade of Night' + (' (Ambush)' if ambush else ''), dmg, '%d Impales extracted, %d left; shards %d; Engulfed%s' % (
            self.extractions - before, len(self.impales), len(self.shards), self._dk_note(dk, more)))
        self._advance(r.use_time)

    def shadow_extraction(self, swap_time=0.0):
        """Spin, hitting twice. If the target is Engulfed: consume it (explosion + remnant) and manifest a regular
        Shade that Backstabs. From Stealth it is an Ambush (consumes Darkness, echoed by the Shades already there)."""
        self._swap_to(1, swap_time)
        ambush = self.stealth and value('se_ambush')
        self.stealth = False
        before = self.extractions
        dk, more = self._ambush_darkness() if ambush else (0.0, 1.0)
        more_all = more if value('darkness_whole_ambush') else 1.0
        echoing = self.active_shades()
        r, dmg = self._hits('Shadow Extraction', ambushing=ambush, count=value('se_hits_per_use'), more=more)
        consumed = self.engulfed()
        if consumed:
            dmg += self._explode('ambush consume' if ambush else 'consumed')
            if value('se_shade_regular'):
                self._add_shade()
            bs_amb = ambush and value('backstab_ambushing')
            dmg += self._hits('Backstab', ambushing=bs_amb, more=more_all if bs_amb else 1.0)[1]
        if ambush:
            shades = echoing if value('new_shade_skips_own_attack') else self.active_shades()
            dmg += self._echoes(lambda f: self._hits('Shadow Extraction', ambushing=True, factor=f,
                                                     count=value('se_hits_per_use'), more=more_all, by_shade=True)[1], shades)
            self._after_ambush()
        self._record('Shadow Extraction' + (' (Ambush)' if ambush else ''), dmg, '%s%d Impales extracted, %d left%s' % (
            'consumed Engulf: explosion + Shade Backstab; ' if consumed else 'not Engulfed; ',
            self.extractions - before, len(self.impales), self._dk_note(dk, more)))
        self._advance(r.use_time)

    def _bs_init(self):
        if self.bs_uses is None:
            r = self.o.query('Bloodstalker', **self._static_cfg())
            self.bs_max = int(r['skillData'].get('storedUses') or 1)
            self.bs_cd = r.get('Cooldown') or r['skillData'].get('cooldown') or 9
            self.bs_uses = self.bs_max

    def can_bloodstalk(self):
        self._bs_init()
        return self.bs_uses > 0

    def bloodstalker(self):
        """Spell: enter Stealth, create a Shade, mark a Prey (no damage). Packs: the Prey's death triggers
        Death's Dagger on the other (Deathtouched) enemies, counted as area damage."""
        assert self.can_bloodstalk()
        r = self.o.query('Bloodstalker')
        self.bs_uses -= 1
        if self.bs_ready_at is None:
            self.bs_ready_at = self.t + self.bs_cd
        self._add_shade()
        self._enter_stealth('Bloodstalker')
        self.prey_until = self.t + (r.get('Duration') or 8.0)
        self._record('Bloodstalker', 0, 'stealth, shade, Prey marked; Darkness %.0f' % self.darkness)
        self._advance(r.use_time)

    def _final_strike(self, ambushing, why):
        others = self.active_shades()
        dk, more = self._ambush_darkness() if ambushing else (0.0, 1.0)
        r, total = self._hits('Shade Dash', ambushing=ambushing, more=more)
        shade_amb = ambushing and not value('shade_dashes_not_ambushing')
        shade_more = more if (shade_amb and value('darkness_whole_ambush')) else 1.0
        new_shade = value('final_strike_creates_shade') and value('final_strike_new_shade_dashes')
        if new_shade:
            total += self._hits('Shade Dash', ambushing=shade_amb, more=shade_more, by_shade=True)[1]
        if value('other_shades_repeat_dash'):
            for _ in others:
                total += self._hits('Shade Dash', ambushing=shade_amb, more=shade_more, by_shade=True)[1]
        if value('final_strike_creates_shade'):
            self._add_shade()
        if self.empowered_bursts > 0:
            total += self._hits('Virulent Burst')[1]
            self.empowered_bursts -= 1
        if ambushing:
            self._after_ambush()
        self._record('Shadow Assault: Final Strike', total, '%s; player hit + %s%d other shade dash(es)%s%s' % (
            why, 'new shade dash + ' if new_shade else '', len(others), ', ambush' if ambushing else '', self._dk_note(dk, more)))
        return r

    def shadow_assault(self):
        if self.stealth and value('sa_ambush_skips_to_final'):
            self.stealth = False
            r = self._final_strike(True, 'ambush skips to Final')
            self.combo = 0
            self.crescendo_pending = self.crescendo
        elif self.crescendo_pending:
            self.crescendo_pending = False
            if value('crescendo_final_creates_shade'):
                r = self._final_strike(False, 'Crescendo repeat')
            else:
                r, dmg = self._hits('Shade Dash')
                self._record('Shadow Assault: Final Strike', dmg, 'Crescendo repeat, no new shade')
        elif self.combo >= value('sa_combo_length') - 1:
            r = self._final_strike(False, 'combo step 3')
            self.combo = 0
            self.crescendo_pending = self.crescendo
        else:
            r, dmg = self._hits('Shadow Assault', 'Strikes')
            if self.empowered_bursts > 0:
                dmg += self._hits('Virulent Burst')[1]
                self.empowered_bursts -= 1
            self.combo += 1
            self._record('Shadow Assault: strike %d' % self.combo, dmg)
        self._advance(r.use_time)

    # --- running a policy ----------------------------------------------------------------------
    def run(self, policy, seconds):
        while self.t < seconds:
            policy(self)
            self._kills()
        self._advance(0)
        return self

    def damage_by(self, t):
        return sum(d for (tt, d, _) in self.events if tt < t)

    def damage_breakdown(self, t=None):
        out = {}
        for tt, d, src in self.events:
            if t is None or tt < t:
                out[src] = out.get(src, 0) + d
        return out
