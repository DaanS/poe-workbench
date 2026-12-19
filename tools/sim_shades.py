"""Question: to reach 3 Shades quickly, spam Shadow Assault or loop Shroud + Shadow Assault?

Usage: python3 -I tools/sim_shades.py [Character] [--seconds N] [--log]
Uses builds/<Character>.xml with builds/progress/<Character>.args (campaign progress) as PoB base config.
Fight starts fresh: no Stealth, no Shades, no Jagged Edge shards, no Impales on the target.
"""
import os, re, sys, argparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from sim.oracle import Oracle
from sim import rotations as R
from sim.oracle import MissingSkill
from sim import character as C
from sim.engine import Sim
from sim.report import footer, skipped, first_run
from sim.rules import RULES, assumed, override


def supports_from_build(xml_path):
    """{active skill name: [support names]} from the PoB build's skill groups."""
    s = open(xml_path, errors='replace').read()
    out = {}
    for grp in re.findall(r'<Skill [^>]*>(.*?)</Skill>', s, re.S):
        names = re.findall(r'nameSpec="([^"]*)"', grp)
        if names:
            out[names[0]] = names[1:]
    return out


ROTATIONS = {
    'Shadow Assault only': lambda s: s.shadow_assault(),
    'Shroud whenever available (not in Stealth), else Shadow Assault':
        lambda s: s.shroud() if (s.can_shroud() and not s.stealth) else s.shadow_assault(),
    'Shroud when available, but take the Crescendo repeat first':
        lambda s: s.shadow_assault() if s.crescendo_pending
        else (s.shroud() if (s.can_shroud() and not s.stealth) else s.shadow_assault()),
    'Crescendo repeat first, Shroud, else Bloodstalker, else Shadow Assault':
        lambda s: s.shadow_assault() if (s.crescendo_pending or s.stealth)
        else (s.shroud() if s.can_shroud() else (s.bloodstalker() if s.can_bloodstalk() else s.shadow_assault())),
    'Shroud only while < 3 Shades, else Shadow Assault':
        lambda s: s.shroud() if (s.can_shroud() and not s.stealth and len([e for e in s.shades if e > s.t]) < 3)
        else s.shadow_assault(),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character', nargs='?', default=None, help='default: the only known character')
    ap.add_argument('--seconds', type=float, default=20)
    ap.add_argument('--log', action='store_true')
    ap.add_argument('--kill-interval', type=float, default=1.0, help='packs: seconds between kills (default 1.0)')
    ap.add_argument('--rule', action='append', default=[], help='override a rule: name=true|false|number')
    a = ap.parse_args()
    for spec in a.rule:
        override(spec)
        print('rule override:', spec)
    a.character = C.resolve(a.character)
    C.require_class(a.character, 'Shadow', 'sim_shades.py')
    build = C.build_path(a.character)
    supports = supports_from_build(build)
    o = R.oracle(build, a.character)
    try:
        print('Supports: Shadow Assault %s, Shroud %s' % (supports.get('Shadow Assault'), supports.get('Shroud')))
        results, missing = [], []
        for fight, kills in (('boss (no kills)', None), ('packs (kill every %.1fs)' % a.kill_interval, a.kill_interval)):
            for name, policy in ROTATIONS.items():
                try:
                    sim = R.make_sim(o, build, kill_interval=kills, immobilise_after=None if kills else 10.0).run(policy, a.seconds)
                except MissingSkill as e:
                    missing.append(('%s / %s' % (fight, name), e.skill))
                    continue
                results.append((fight, name, sim))
        print('%-16s %-70s %7s %7s %7s | %6s %6s %6s %6s | %s' % ('fight', 'rotation', '1 shade', '2', '3',
              'dmg 3s', '6s', '10s', '%ds' % a.seconds, 'Shroud uses'))
        for fight, name, sim in results:
            p = sim.shade_peak_at
            f = lambda n: ('%.2fs' % p[n]) if n in p else '-'
            uses = sum(1 for e in sim.log if e[1] == 'Shroud')
            bs = sum(1 for e in sim.log if e[1] == 'Bloodstalker')
            extra = ("; Bloodstalker %d, Death's Dagger %.0f area" % (bs, sim.dd_damage)) if bs else ''
            print('%-16s %-70s %7s %7s %7s | %6.0f %6.0f %6.0f %6.0f | %d (%d from kills)%s' % (
                fight[:16], name, f(1), f(2), f(3), sim.damage_by(3), sim.damage_by(6), sim.damage_by(10),
                sim.damage_by(a.seconds), uses, sim.shroud_resets, extra))
        if a.log:
            for fight, name, sim in results:
                print('\n== %s / %s' % (fight, name))
                for (t, act, dmg, shades, note) in sim.log[:20]:
                    print('  %6.2fs  %-32s %7.1f  shades=%d  %s' % (t, act, dmg, shades, note))
        skipped(missing)
        footer(first_run(results))
    finally:
        o.close()


if __name__ == '__main__':
    main()
