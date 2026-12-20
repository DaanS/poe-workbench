"""Question: on a boss, does Necrotic Poison (Viper's Bite, Cobra Lash, Lethal Venom, Necrosectomy, Instilled Venom)
make a poison rotation competitive with Shadow Assault?

Necrotic Poison stacks without limit. Viper Strike keeps 2 poisons dealing damage, but the weaker ones stay on the
target; Viper's Bite turns all of them into Necrotic Poison (player saw up to 10 stacks). Cobra Lash replaces them with
Necrotic Poison based on its own hit. The skills you don't use yet are added to a variant build
(builds/variants/<Character>-necrotic.xml, regenerated from the current build on every run; skills the build already
has are used as they are, with their own supports; added gems at --gem-level (default: Viper Strike's level) with
Viper Strike's supports).

Every rotation runs twice: Shroud as the only Stealth skill, and with Bloodstalker as a second one.
What-ifs add the lines of nodes you don't have (Lethal Venom on top of your ascendancy, Necrosectomy, Instilled Venom).

Usage: python3 -I tools/sim_necrotic.py [Character] [--seconds N] [--knives N] [--gem-level N] [--log TEXT]
       [--log-actions N] [--rule name=value]
"""
import os, sys, argparse, subprocess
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
from sim.policies import stealth_skill, viper_empowered_first, ek20_shadow_assault, vs_convert
from sim.rotations import viper_level, ensure_variant

LETHAL_VENOM = ['Poisons you inflict deal Damage 30% faster',
                'Cannot inflict non-Necrotic Poison on targets already inflicted with non-Necrotic Poison',
                'Non-Necrotic Poison you inflict has 50% chance to be re-inflicted as Necrotic Poison after expiring, '
                'with an unscalable duration of 16 seconds']
NECROSECTOMY = ['15% increased Impale Magnitude per Necrotic Poison on target, up to a maximum of 45%']
INSTILLED = ['15% increased Poison Duration', '10% chance to Wither on Hit for 4 seconds per Necrotic Poison on targets']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character', nargs='?', default=None, help='default: the only known character')
    ap.add_argument('--seconds', type=float, default=30)
    ap.add_argument('--knives', type=int, default=7)
    ap.add_argument('--gem-level', type=int, default=None,
                    help="level of the added Viper's Bite / Cobra Lash gems (default: Viper Strike's level)")
    ap.add_argument('--immobilise-after', type=float, default=10.0)
    ap.add_argument('--log', default=None)
    ap.add_argument('--log-actions', type=int, default=30)
    ap.add_argument('--rule', action='append', default=[])
    a = ap.parse_args()
    for spec in a.rule:
        override(spec)
    a.character = C.resolve(a.character)
    C.require_class(a.character, 'Shadow', 'sim_necrotic.py')
    base = C.build_path(a.character)
    os.makedirs(os.path.join(ROOT, 'builds', 'variants'), exist_ok=True)
    build = os.path.join(ROOT, 'builds', 'variants', a.character + '-necrotic.xml')
    if a.gem_level is None:
        a.gem_level = viper_level(base)
    ensure_variant(base, build, a.gem_level)
    supports = supports_from_build(build)
    o = R.oracle(build, a.character)
    rotations = [
        ('Reference: Viper empowered first (best Viper so far)', viper_empowered_first, ()),
        ('Reference: Shadow Assault guide, Crescendo repeat first', lambda bs: ek20_shadow_assault(bs, True), ()),
    ]
    for n in (2, 3, 4, 6):
        rotations.append(("Viper Strike x%d -> Viper's Bite" % n, lambda bs, n=n: vs_convert(bs, n), ()))
    rotations += [
        ("Viper Strike x3 -> Viper's Bite, Viper's Bite as the Ambush", lambda bs: vs_convert(bs, 3, bite_ambush=True), ()),
        ('Viper Strike x3 -> Cobra Lash', lambda bs: vs_convert(bs, 3, 'cobra'), ()),
        ('Viper Strike x6 -> Cobra Lash', lambda bs: vs_convert(bs, 6, 'cobra'), ()),
        ("Viper Strike x3 -> Viper's Bite  + Necrosectomy", lambda bs: vs_convert(bs, 3), NECROSECTOMY),
        ("Viper Strike x3 -> Viper's Bite  + Instilled Venom", lambda bs: vs_convert(bs, 3), INSTILLED),
        ("Viper Strike x3 -> Viper's Bite  + Lethal Venom (what-if)", lambda bs: vs_convert(bs, 3), LETHAL_VENOM),
        ('Viper empowered first  + Lethal Venom (what-if)', viper_empowered_first, LETHAL_VENOM),
    ]
    try:
        print("%ds on a boss; %d knives hit per throw; Viper's Bite / Cobra Lash at level %d" % (
            a.seconds, a.knives, a.gem_level))
        print('%-62s %-4s %7s | %6s %6s %7s %7s | %5s %5s %5s' % (
            'rotation', 'BS', 'total', 'hits', 'impale', 'poison', 'necro', 'ambsh', 'nec@', 'necMx'))
        runs, missing = [], []
        for name, mk, extra in rotations:
            for bs in (False, True):
                try:
                    sm = R.make_sim(o, build, knives_hitting=a.knives, immobilise_after=a.immobilise_after, extra_lines=extra)
                    sm.necro_log = []
                    sm.run(_tracked(mk(bs)), a.seconds)
                except MissingSkill as e:
                    missing.append((name + (' + Bloodstalker' if bs else ''), e.skill))
                    continue
                runs.append((name, bs, sm))
                b = sm.damage_breakdown(a.seconds)
                imp = b.get('Impale', 0) + b.get('Impale (spectral)', 0)
                poison = b.get('poison', 0)
                hits = sum(v for k, v in b.items() if k not in ('poison', 'Impale', 'Impale (spectral)'))
                nl = sm.necro_log or [0]
                print('%-62s %-4s %7.0f | %6.0f %6.0f %7.0f %6.0f%% | %5d %5.1f %5.1f' % (
                    name, 'yes' if bs else 'no', sm.damage_by(a.seconds), hits, imp, poison,
                    100 * sm.necrotic_damage / poison if poison else 0, sm.ambushes, sum(nl) / len(nl), max(nl)))
        print('BS = Bloodstalker as a second Stealth skill; necro = share of poison damage from Necrotic Poison; '
              'nec@ = average Necrotic stacks on the target (sampled per action); necMx = most at once')
        if a.log:
            for name, bs, sm in runs:
                if a.log.lower() in name.lower():
                    n = a.log_actions or len(sm.log)
                    print('\n== %s%s (%s)' % (name, ' + Bloodstalker' if bs else '',
                                             'whole fight' if n >= len(sm.log) else 'first %d actions' % n))
                    for (t, act, dmg, shades, note) in sm.log[:n]:
                        print('  %6.2fs  %-28s %7.1f  shades=%d  %s' % (t, act, dmg, shades, note))
        skipped(missing)
        footer(first_run(runs[2:] + runs))
    finally:
        o.close()


def _tracked(policy):
    def p(sm):
        sm.necro_log.append(sm.necrotic_stacks())
        policy(sm)
    return p


if __name__ == '__main__':
    main()
