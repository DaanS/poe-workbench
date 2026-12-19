"""Question: on a boss, how do Blade of Night / Grasp of Darkness, Shadow Extraction and Bloodstalker rotations
compare with the best Viper Strike rotations so far?

Every rotation runs twice: Shroud as the only Stealth skill, and with Bloodstalker as a second one (used when Shroud
has no use left). The boss is Immobilised once (right after the first Ambush 10 s or later, --immobilise-after).

Usage: python3 -I tools/sim_boss.py [Character] [--seconds N] [--knives N] [--immobilise-after S] [--log TEXT]
       [--log-actions N (0 = whole fight)] [--rule name=value]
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
from sim.rules import override, value
from sim.buildinfo import supports_from_build, jagged_edge_shard_cap
from sim.policies import (stealth_skill, spectral, viper_empowered_first, viper_spectral20, bon_se, ek20_shadow_assault, bon_spam, bon_oneshot, mean_ambush, consumer)  # noqa: F401 (re-exported)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character', nargs='?', default=None, help='default: the only known character')
    ap.add_argument('--seconds', type=float, default=30)
    ap.add_argument('--knives', type=int, default=7, help='Ethereal Knives that hit the boss per throw')
    ap.add_argument('--immobilise-after', type=float, default=10.0)
    ap.add_argument('--log', default=None, help='print the event log of rotations whose name contains this text')
    ap.add_argument('--log-actions', type=int, default=30, help='actions to print per log (0 = whole fight)')
    ap.add_argument('--rule', action='append', default=[])
    a = ap.parse_args()
    for spec in a.rule:
        override(spec)
    a.character = C.resolve(a.character)
    C.require_class(a.character, 'Shadow', 'sim_boss.py')
    build = C.build_path(a.character)
    supports = supports_from_build(build)
    o = R.oracle(build, a.character)
    rotations = [
        ('Viper: empowered first, re-stealth, 1 throw, knives when empty', viper_empowered_first),
        ('Viper: Stealth for 20 Spectral Impales', viper_spectral20),
        ('Viper: Stealth for 20 Spectral, Blade of Night keeps boss Engulfed', lambda bs: viper_spectral20(bs, True)),
        ('Blade of Night <-> Shadow Extraction, no Stealth', lambda bs: bon_se(bs, stealth=False)),
        ('Blade of Night -> Stealth -> Shadow Extraction Ambush', lambda bs: bon_se(bs)),
        ('BoN -> Stealth -> knives (Spectral) -> Shadow Extraction Ambush', lambda bs: bon_se(bs, knives=True)),
        ('Guide: Stealth -> knives to 20 Impales -> Shadow Assault Ambush, spam SA', ek20_shadow_assault),
        ('  same, but take the Crescendo repeat before re-stealthing', lambda bs: ek20_shadow_assault(bs, True)),
        ('Guide: Stealth -> Blade of Night Ambush, spam Blade of Night', bon_spam),
        ('Knives to 20 -> Blade of Night Ambush, spam Blade of Night', lambda bs: consumer(bs, 'BoN', False)),
        ('Knives to 20 -> Shadow Extraction Ambush, spam Shadow Extraction', lambda bs: consumer(bs, 'SE', False)),
        ('  same as BoN, knives when the target has no Impales', lambda bs: consumer(bs, 'BoN', True)),
        ('  same as Shadow Extraction, knives when no Impales', lambda bs: consumer(bs, 'SE', True)),
    ]
    try:
        print('%ds on a boss; %d knives hit per throw; boss Immobilised once after the first Ambush at >= %.0fs' % (
            a.seconds, a.knives, a.immobilise_after))
        print('%-72s %-5s %7s | %6s %6s %6s %5s | %5s %4s %4s %6s %5s' % (
            'rotation', 'BS', 'total', 'hits', 'impale', 'poison', 'expl', 'ambsh', 'Dk/a', 'Rage', 'extr', 'shades'))
        runs, missing = [], []
        for name, mk in rotations:
            for bs in (False, True):
                try:
                    sm = R.make_sim(o, build, knives_hitting=a.knives, immobilise_after=a.immobilise_after).run(mk(bs), a.seconds)
                except MissingSkill as e:
                    missing.append((name + (' + Bloodstalker' if bs else ''), e.skill))
                    continue
                runs.append((name, bs, sm))
                b = sm.damage_breakdown(a.seconds)
                imp = b.get('Impale', 0) + b.get('Impale (spectral)', 0)
                poison = b.get('poison', 0)
                hits = sum(v for k, v in b.items() if k not in ('poison', 'Impale', 'Impale (spectral)'))
                print('%-72s %-5s %7.0f | %6.0f %6.0f %6.0f %5d | %5d %4.1f %4.1f %6d %5s' % (
                    name, 'yes' if bs else 'no', sm.damage_by(a.seconds), hits, imp, poison, sm.explosions,
                    sm.ambushes, sm.darkness_consumed / sm.ambushes if sm.ambushes else 0, sm.rage_seconds / sm.t,
                    sm.extractions,
                    max(sm.shade_peak_at) if sm.shade_peak_at else 0))
        print('BS = Bloodstalker as a second Stealth skill; expl = Engulf explosions; ambsh = Ambushes; '
              'Dk/a = Darkness counted per Ambush; Rage = average Rage; extr = Impales extracted; shades = most Shades at once')
        if a.log:
            for name, bs, sm in runs:
                if a.log.lower() in name.lower():
                    n = a.log_actions or len(sm.log)
                    print('\n== %s%s (%s)' % (name, ' + Bloodstalker' if bs else '',
                                             'whole fight' if n >= len(sm.log) else 'first %d actions' % n))
                    for (t, act, dmg, shades, note) in sm.log[:n]:
                        print('  %6.2fs  %-28s %7.1f  shades=%d  %s' % (t, act, dmg, shades, note))
        skipped(missing)
        footer(first_run(runs))
    finally:
        o.close()


if __name__ == '__main__':
    main()
