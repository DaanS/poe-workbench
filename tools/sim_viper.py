"""Question: after a Viper Strike Ambush, spam the empowered attacks, or re-stealth for more Spectral Impales?

Loop under test: Shroud -> Ethereal Knives from Stealth (Spectral Impales, Stealth kept) -> Viper Strike Ambush
(Viper Strike + Virulent Burst, echoed by every Shade, each hit extracting the strongest Impale) -> ...

Usage: python3 -I tools/sim_viper.py [Character] [--seconds N] [--knives N] [--kill-interval S] [--log NAME]
"""
import os, sys, argparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from sim.oracle import Oracle
from sim import rotations as R
from sim.oracle import MissingSkill
from sim import character as C
from sim.engine import Sim
from sim.report import footer, skipped, first_run
from sim.rules import RULES, assumed, override, value
from sim.buildinfo import supports_from_build, jagged_edge_shard_cap


def _stealth(s, bloodstalker):
    if s.can_shroud():
        return s.shroud
    if bloodstalker and s.can_bloodstalk():
        return s.bloodstalker
    return None


def restealth(ek_throws, empowered_first, refill_with_knives=False, restealth_at_all=True, bloodstalker=False):
    """bloodstalker: Bloodstalker is a second Stealth skill, used when Shroud has no use left."""
    def policy(s):
        n = getattr(s, '_ek_count', 0)
        if s.stealth:
            if n < ek_throws:
                s.ethereal_knives()
                s._ek_count = n + 1
            else:
                s.viper_strike()
                s._ek_count = 0
                s._ambushes = getattr(s, '_ambushes', 0) + 1
        elif _stealth(s, bloodstalker) and (restealth_at_all or not getattr(s, '_ambushes', 0)) \
                and not (empowered_first and s.empowered_bursts > 0):
            _stealth(s, bloodstalker)()
        elif refill_with_knives and not s.impales:
            s.ethereal_knives()
        else:
            s.viper_strike()
    return policy


ROTATIONS = {
    'opener only, then Viper spam (never re-stealth)': restealth(1, True, restealth_at_all=False),
    're-stealth ASAP (drop empowered attacks), 1 throw': restealth(1, False),
    'empowered attacks first, then re-stealth, 1 throw': restealth(1, True),
    'empowered attacks first, then re-stealth, 2 throws': restealth(2, True),
    'empowered first, re-stealth, 1 throw, knives when out of Impales': restealth(1, True, refill_with_knives=True),
    're-stealth ASAP, 1 throw, + Bloodstalker': restealth(1, False, bloodstalker=True),
    'empowered first, re-stealth, 1 throw, knives when empty, + Bloodstalker':
        restealth(1, True, refill_with_knives=True, bloodstalker=True),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character', nargs='?', default=None, help='default: the only known character')
    ap.add_argument('--seconds', type=float, default=20)
    ap.add_argument('--knives', type=int, default=7, help='Ethereal Knives hitting the target per throw (default 7)')
    ap.add_argument('--kill-interval', type=float, default=1.0)
    ap.add_argument('--log', default=None, help='print the event log of rotations whose name contains this text')
    ap.add_argument('--rule', action='append', default=[])
    a = ap.parse_args()
    for spec in a.rule:
        override(spec)
    a.character = C.resolve(a.character)
    C.require_class(a.character, 'Shadow', 'sim_viper.py')
    build = C.build_path(a.character)
    supports = supports_from_build(build)
    cap = jagged_edge_shard_cap(build)
    o = R.oracle(build, a.character)
    try:
        print('Jagged Edge max shards %d; %d knives hit per throw; Viper Strike supports %s' % (
            cap, a.knives, supports.get('Viper Strike')))
        rows, missing = [], []
        for fight, kills in (('boss', None), ('packs', a.kill_interval)):
            for name, pol in ROTATIONS.items():
                try:
                    s = R.make_sim(o, build, kill_interval=kills, knives_hitting=a.knives,
                                   immobilise_after=None if kills else 10.0).run(pol, a.seconds)
                except MissingSkill as e:
                    missing.append(('%s / %s' % (fight, name), e.skill))
                    continue
                rows.append((fight, name, s))
        print('\n%-6s %-72s %7s %7s %7s | %6s %6s %6s %6s | %5s %6s %6s' % (
            'fight', 'rotation', 'dmg 5s', '10s', '%ds' % a.seconds, 'hits', 'impale', 'poison', 'area*',
            'extr', 'stlth', 'ambush'))
        for fight, name, s in rows:
            b = s.damage_breakdown(a.seconds)
            imp = b.get('Impale', 0) + b.get('Impale (spectral)', 0)
            poison = b.get('poison', 0)
            hits = sum(v for k, v in b.items() if k not in ('poison', 'Impale', 'Impale (spectral)'))
            uses = sum(1 for e in s.log if e[1] in ('Shroud', 'Bloodstalker'))
            amb = sum(1 for e in s.log if '(Ambush)' in e[1])
            print('%-6s %-72s %7.0f %7.0f %7.0f | %6.0f %6.0f %6.0f %6.0f | %5d %6d %6d' % (
                fight, name, s.damage_by(5), s.damage_by(10), s.damage_by(a.seconds), hits, imp, poison,
                s.area_damage, s.extractions, uses, amb))
        print("* area: Spectral Impale + Death's Dagger damage to OTHER enemies (not in the single-target totals); "
              'stlth = Shroud + Bloodstalker uses')
        if a.log:
            for fight, name, s in rows:
                if a.log.lower() in name.lower():
                    print('\n== %s / %s' % (fight, name))
                    for (t, act, dmg, shades, note) in s.log[:24]:
                        print('  %6.2fs  %-26s %7.1f  shades=%d  %s' % (t, act, dmg, shades, note))
        skipped(missing)
        footer(first_run(rows))
    finally:
        o.close()


if __name__ == '__main__':
    main()
