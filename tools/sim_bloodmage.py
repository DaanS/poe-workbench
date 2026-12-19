"""Question: on a boss, what do Exsanguinate's Corrupted Blood and Blood Reservoir add, and how should they be used?

Rotations (single target): Exsanguinate only (its own Corrupted Blood is never removed), the payoff skill only,
Exsanguinate until the Corrupted Blood covers a payoff hit then the payoff, and that plus Blood Reservoir (when full
or when the fight is about to end; at a lower fill; or only when full). The payoff skill is the build's first damaging
skill that doesn't inflict Corrupted Blood, or --payoff.

Works on a Witch character, or on a planning build without a character: --build <xml> --enemy-level N (no quest
rewards then), e.g. tests/fixtures/BloodMage-lvl40.xml.

Usage: python3 -I tools/sim_bloodmage.py [Character] [--build XML --enemy-level N] [--seconds 60] [--payoff SKILL]
       [--enemy-life N|normal] [--fill PCT] [--log TEXT] [--log-actions N] [--rule name=value]
"""
import os, sys, argparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from sim import rotations as R
from sim import character as C
from sim import policies as P
from sim.report import footer
from sim.rules import override


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character', nargs='?', default=None, help='a Witch character (default: the only known one)')
    ap.add_argument('--build', help='a planning build instead of a character (needs --enemy-level)')
    ap.add_argument('--enemy-level', type=int, help='with --build: the enemy level (no quest rewards)')
    ap.add_argument('--seconds', type=float, default=60)
    ap.add_argument('--payoff', help="skill that cashes in Corrupted Blood (default: the build's first damaging "
                                     "skill that doesn't inflict it)")
    ap.add_argument('--enemy-life', help='the boss\'s maximum Life for the Corrupted Blood cap (half of it); '
                                         '"normal" = a normal monster of the enemy level (default: no cap)')
    ap.add_argument('--normal', action='store_true', help='the target is a normal monster (Pin threshold), not a boss')
    ap.add_argument('--fill', type=float, default=50, help='the lower reservoir fill to compare (%%)')
    ap.add_argument('--log', default=None, help='print the event log of rotations whose name contains this text')
    ap.add_argument('--log-actions', type=int, default=30, help='actions to print per log (0 = whole fight)')
    ap.add_argument('--rule', action='append', default=[])
    a = ap.parse_args()
    for spec in a.rule:
        override(spec)
    if a.build:
        if a.enemy_level is None:
            ap.error('--build needs --enemy-level')
        build, character = os.path.abspath(a.build), None
        if C.class_info(build)[0] != 'Witch':
            raise C.CharacterError('sim_bloodmage.py is made for a Witch; %s is a %s build' % (a.build, C.class_info(build)[0]))
        o = R.oracle(build, None, ['enemyIsBoss=None', 'enemyLevel=%d' % a.enemy_level])
    else:
        character = C.resolve(a.character)
        C.require_class(character, 'Witch', 'sim_bloodmage.py')
        build = C.build_path(character)
        o = R.oracle(build, character)
    try:
        probe = R.make_sim(o, build)
        if 'Exsanguinate' not in probe.skills:
            raise C.CharacterError('the build has no Exsanguinate (Blood Barbs or an Offering Wand)')
        payoff = a.payoff or probe.payoff_skill()
        enemy_life = None
        if a.enemy_life == 'normal':
            enemy_life = probe.monster_life
        elif a.enemy_life:
            enemy_life = float(a.enemy_life)
        pay = lambda: P.exsanguinate_payoff(payoff)
        rotations = [('Exsanguinate only', P.exsanguinate_only())]
        if payoff:
            rotations += [('%s only' % payoff, P.skill_only(payoff)),
                          ('Exsanguinate until CB covers a %s hit, then %s' % (payoff, payoff), pay())]
        base = pay if payoff else P.exsanguinate_only
        if probe.reservoir:
            rotations += [('  + Blood Reservoir when full or before the fight ends', P.with_reservoir(base())),
                          ('  + Blood Reservoir at %.0f%% full or before the end' % a.fill, P.with_reservoir(base(), a.fill)),
                          ('  + Blood Reservoir only when full', P.with_reservoir(base(), dump_at_end=False))]
        print('%.0fs on %s (single target); payoff skill: %s; Corrupted Blood cap: %s' % (
            a.seconds, 'a normal monster' if a.normal else 'a boss', payoff or 'none in the build',
            'none' if enemy_life is None else '%.0f (half of %.0f enemy Life)' % (enemy_life / 2, enemy_life)))
        print('%-62s %7s | %6s %6s %6s | %6s %6s %6s %4s %5s' % (
            'rotation', 'total', 'hits', 'CB', 'expel', 'spent', 'leech', 'remn', 'unpd', 'low%') + '  full%  pinned')
        runs = []
        for name, pol in rotations:
            sm = R.make_sim(o, build, enemy_life=enemy_life, boss=not a.normal).run(pol, a.seconds)
            runs.append((name, sm))
            b = sm.damage_breakdown(a.seconds)
            cb, ex = b.get('Corrupted Blood', 0), b.get('Blood Expulsion', 0)
            s = sm.st
            print('%-62s %7.0f | %6.0f %6.0f %6.0f | %6.0f %6.0f %6.0f %4d %5.0f' % (
                name, sm.damage_by(a.seconds), sum(b.values()) - cb - ex, cb, ex, s['life_spent'], s['leech'],
                s['remnant_life'], s['unpaid'], 100 * s['min_life'] / sm.max_life)
                + '  %4.0f%%  %4.1fs' % (100 * s['full_s'] / max(sm.t, 1e-9), s['pinned_s']))
        print('hits = damage of the hits themselves; CB = extra damage from Corrupted Blood removed; expel = Blood '
              'Expulsion; spent / leech / remn = Life spent on costs, recovered by leech, gained from Life Remnants; '
              'unpd = uses whose Life cost was more than your Life; low% = lowest Life; full% = share of the fight on Full '
              'Life (feeds "on Full Life" lines); pinned = seconds the target was Pinned')
        if a.log:
            for name, sm in runs:
                if a.log.lower() in name.lower():
                    n = a.log_actions or len(sm.log)
                    print('\n== %s (%s)' % (name, 'whole fight' if n >= len(sm.log) else 'first %d actions' % n))
                    for (t, act, dmg, life, note) in sm.log[:n]:
                        print('  %6.2fs  %-18s %7.1f  Life %3d%%  %s' % (t, act, dmg, life, note))
        footer(runs[-1][1] if probe.reservoir else runs[0][1])
    finally:
        o.close()


if __name__ == '__main__':
    main()
