"""Question: on a boss, how do the Impale generators compare?

Part 1 (per use, no extractor): Impales and stored damage per use, time per use, stored damage per second spent
generating, and the generator's own hit damage.
Part 2 (30 s boss fight): "generate when the target has no Impales left, otherwise extract", with Viper Strike and
Blade of Night as extractors, against an extractor-only baseline.

Usage: python3 -I tools/sim_impale_gens.py [Character] [--seconds N] [--swap S] [--rule name=value]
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character', nargs='?', default=None, help='default: the only known character')
    ap.add_argument('--seconds', type=float, default=30)
    ap.add_argument('--swap', type=float, default=0.3, help='weapon swap time for the trap (s), assumed')
    ap.add_argument('--rule', action='append', default=[])
    a = ap.parse_args()
    for spec in a.rule:
        override(spec)
    a.character = C.resolve(a.character)
    C.require_class(a.character, 'Shadow', 'sim_impale_gens.py')
    build = C.build_path(a.character)
    supports = supports_from_build(build)
    o = R.oracle(build, a.character)
    mk = lambda **kw: R.make_sim(o, build, **kw)
    try:
        # ---------------- Part 1: per use ----------------
        s = mk()
        ipt = value('shrapnel_impales_per_hit')
        rows, missing = [], []

        def block(label, fn):      # one generator's rows; skipped when the build lacks a skill it needs
            try:
                rows.extend(fn())
            except MissingSkill as e:
                missing.append((label, e.skill))

        def ek_rows():
            ek, st = o.query('Ethereal Knives', 'Standard', impaleUptime=0), s._stored_per_impale('Ethereal Knives', 'Standard')
            return [('Ethereal Knives, %d knives hit' % n, n, st, ek.use_time, ek.per_use * n) for n in (5, 7, 10)]

        def wb_rows():
            wb, st = o.query('Whirling Blades', impaleUptime=0), s._stored_per_impale('Whirling Blades')
            return [('Whirling Blades, %d blades hit' % n, n, st, wb.use_time, wb.per_use * n) for n in (5, 10, 15)]

        def trap_rows():
            trap, throw = o.query('id:ShrapnelTrapPlayer', impaleUptime=0), o.query('id:ShrapnelTrapThrowPlayer')
            st = s._stored_per_impale('id:ShrapnelTrapPlayer')
            return [('Shrapnel Trap (+%.1fs swap)' % a.swap, ipt, st, throw.use_time + a.swap, trap.per_use)]

        def spectral_rows():
            ek, shroud, st = o.query('Ethereal Knives', 'Standard', impaleUptime=0), o.query('Shroud'), s._spectral_stored()
            return [('Shroud + Ethereal Knives (Stealth), %d knives' % n, n, st, shroud.use_time + ek.use_time, 0.0)
                    for n in (5, 7, 10)]

        block('Ethereal Knives', ek_rows)
        block('Whirling Blades', wb_rows)
        block('Shrapnel Trap', trap_rows)
        block('Shroud + Ethereal Knives (Stealth)', spectral_rows)
        print('Part 1: per use (stored = damage an Impale adds when extracted; Spectral also deals 60%% to the area)')
        print('%-46s %7s %8s %8s %6s %9s %8s' % ('generator', 'Impales', 'stored', 'stored', 'time', 'stored/s', 'own hit'))
        print('%-46s %7s %8s %8s %6s %9s %8s' % ('', '/use', '/Impale', '/use', '/use', 'spent', 'dmg/use'))
        for name, n, st, t, own in rows:
            print('%-46s %7d %8.1f %8.0f %5.2fs %9.0f %8.0f' % (name, n, st, n * st, t, n * st / t, own))
        if o.has_skill('Shrapnel Trap') and o.has_skill('Shroud'):
            throw = o.query('id:ShrapnelTrapThrowPlayer')
            print('Cooldowns: Shrapnel Trap %d uses, %.1fs each; Shroud %d uses (Second Wind), %.1fs each, no kill resets on a boss' % (
                int(throw['skillData']['storedUses']), throw['skillData']['cooldown'], s.shroud_max, s.shroud_cd))

        # ---------------- Part 2: 30 s boss ----------------
        def pol(gen, extractor):
            def p(sim):
                if gen and not sim.impales and gen(sim):
                    return
                extractor(sim)
            return p
        gens = {
            'none (extractor only)': None,
            'Ethereal Knives (7 hit)': lambda sm: (sm.ethereal_knives(), True)[1],
            'Whirling Blades (10 hit)': lambda sm: (sm.whirling_blades(10, a.swap), True)[1],
            'Shrapnel Trap when available': lambda sm: (sm.shrapnel_trap(a.swap), True)[1] if sm.can_trap() else False,
            'Trap when available, else Ethereal Knives': lambda sm: (sm.shrapnel_trap(a.swap), True)[1] if sm.can_trap()
                else (sm.ethereal_knives(), True)[1],
            'Trap when available, else Whirling Blades (10)': lambda sm: (sm.shrapnel_trap(a.swap), True)[1] if sm.can_trap()
                else (sm.whirling_blades(10), True)[1],
        }
        extractors = {'Viper Strike': lambda sm: sm.viper_strike(), 'Blade of Night': lambda sm: sm.blade_of_night()}

        def spectral_loop(extractor, target=20):
            """Whenever Shroud is available: Shroud, Ethereal Knives from Stealth until `target` Spectral Impales,
            then Ambush with the extractor. Otherwise: Ethereal Knives when the target is empty, else extract."""
            def p(sm):
                if sm.stealth:
                    if sum(1 for _, spec in sm.impales if spec) < target:
                        sm.ethereal_knives()
                    else:
                        extractor(sm)
                elif sm.can_shroud():
                    sm.shroud()
                elif not sm.impales:
                    sm.ethereal_knives()
                else:
                    extractor(sm)
            return p
        print('\nPart 2: %ds on a boss, "generate when the target has no Impales, else extract"' % a.seconds)
        print('%-15s %-46s %8s | %7s %7s %7s | %5s' % ('extractor', 'generator', 'total', 'hits', 'impale', 'poison', 'extr'))
        logs = []
        for ex_name, ex in extractors.items():
            runs = [(g_name, pol(g, ex)) for g_name, g in gens.items()]
            runs.append(('Ethereal Knives + Stealth for 20 Spectral Impales', spectral_loop(ex)))
            for g_name, policy in runs:
                try:
                    sm = mk(knives_hitting=7).run(policy, a.seconds)
                except MissingSkill as e:
                    missing.append(('%s / %s' % (ex_name, g_name), e.skill))
                    continue
                if 'Spectral' in g_name:
                    logs.append((ex_name, sm))
                b = sm.damage_breakdown(a.seconds)
                imp = b.get('Impale', 0) + b.get('Impale (spectral)', 0)
                poison = b.get('poison', 0)
                hits = sum(v for k, v in b.items() if k not in ('poison', 'Impale', 'Impale (spectral)'))
                print('%-15s %-46s %8.0f | %7.0f %7.0f %7.0f | %5d' % (ex_name, g_name, sm.damage_by(a.seconds),
                      hits, imp, poison, sm.extractions))
        for ex_name, sm in logs:
            print('\n== %s / Ethereal Knives + Stealth for 20 Spectral Impales (first 16 actions)' % ex_name)
            for (t, act, dmg, shades, note) in sm.log[:16]:
                print('  %6.2fs  %-26s %7.1f  shades=%d  %s' % (t, act, dmg, shades, note))
        skipped(missing)
        footer(first_run(logs) if logs else s, ['weapon swap to the Clay Trap takes %.1fs (--swap)' % a.swap])
    finally:
        o.close()


if __name__ == '__main__':
    main()
