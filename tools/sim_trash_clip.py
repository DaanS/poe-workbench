"""Question: trash clearing as actually played: how much Darkness each Ambush gets, and what Impale on Blade of Night,
Grim Bargain and Oath of the Brotherhood change.

Input: a scenario file from tools/clip_hud.py (Ambush times read from a recording, with the Darkness the HUD showed
before each Ambush).

Replay: starts with the Darkness the HUD shows at the start; at each recorded Ambush time: Stealth from the skill the
recording shows (Shroud or Bloodstalker; if the replay has no use left, a kill is assumed to have given it back),
Blade of Night Ambush, then --kills kills of Engulfed enemies (Engulf explosion + remnant; assumed, default 1).
An Ambush more than --new-pack s after the previous one starts on a fresh pack (no Engulf, no Impales).
Packs: the Ambush's main hit Engulfs; its later hits (Shade echoes) Impale every Engulfed enemy still standing, 1
Darkness each (within the 50 per second cap). How many are still standing is read per Ambush from the HUD: how much
Darkness comes back in the 1.2 s after it (minus the assumed remnants), divided by what 1 enemy would give. Between
Ambushes nothing gains Darkness (the clip's bar stays flat). Check: the replay's Darkness at each Ambush vs the HUD's.
Variants then replay the same timeline, Stealth skills and enemies:
  - Blade of Night with Rage II or Concentrated Area (or Brutality II) instead of Impale: the first two it doesn't have
  - Grim Bargain (gem level --grim-level: Ambushes count as consuming more Darkness; 3 Darkness per second while you
    have crit recently)
  - Oath of the Brotherhood (all remnants collected when Stealth breaks; 20% increased remnant effect)
  - without Jagged Edge, alone and with Grim Bargain (the player's Spirit fits only one of them, 2026-12-18)
Measure: damage of each Blade of Night Ambush (main hit + Shade echoes) to its target: the one-shot question.
Known bias (2026-12-18): the per-Ambush calibration credits the Impale support with 7-9 Darkness per Ambush; an A/B
pair of recordings (tools/clip_gains.py) measured 0-4. Prefer measured A/B differences for the Impale support.

Usage: python3 -I tools/sim_trash_clip.py scenario.json [--character Name] [--list] [--log]
"""
import os, sys, json, argparse, tempfile, re
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from sim.oracle import Oracle
from sim import rotations as R
from sim import character as C
from sim.engine import Sim
from sim.rules import value
from sim.buildinfo import supports_from_build, jagged_edge_shard_cap
import support_search as ss

GRIM_COUNT_AS = {11: 13, 12: 14, 13: 15, 14: 16, 15: 17, 16: 18, 17: 19, 18: 20}   # gem level -> % (Gems data)
OATH = ['Collect all Remnants in your Presence when Stealth breaks', 'Remnants you create have 20% increased effect']


def grim_lines(level):
    return ['Skills that consume Darkness count as consuming %d%% increased amount of Darkness' % GRIM_COUNT_AS[level],
            'Regenerate 3 Darkness per second if you have dealt a Critical Hit Recently']


def replay(sm, amb, enemies, kills, new_pack, end, dk0=0.0):
    """enemies: per Ambush, the Engulfed enemies each later hit of the Ambush (Shade echoes) lands on."""
    sm._gain_darkness(dk0)
    lead = sm.o.query('Shroud', **sm._cfg(False)).use_time
    out, last, granted = [], None, 0
    for i, a in enumerate(amb):
        t = a['t']
        if sm.t < t - lead:
            sm._advance(t - lead - sm.t)
        if last is None or t - last > new_pack:        # a fresh pack
            sm.impales, sm.poisons, sm.withers, sm.engulfed_until = [], [], [], None
        if not sm.stealth:
            # the recording shows which skill gave Stealth; if the replay has no use left, a kill gave it back
            if a.get('stealth_from') == 'Bloodstalker':
                if not sm.can_bloodstalk():
                    sm.bs_uses += 1
                    granted += 1
                sm.bloodstalker()
            else:
                if not sm.can_shroud():
                    sm.shroud_uses += 1
                    granted += 1
                sm.shroud()
        dk = sm.darkness
        sm.enemies_hit = enemies[i]
        n0 = len(sm.log)
        sm.blade_of_night()
        dmg = next(x[2] for x in sm.log[n0:] if x[1].startswith('Blade of Night'))
        g = sm.darkness
        for _ in range(kills):
            sm.kill(fresh_target=False)
        out.append(dict(t=t, seen=a['before'], sim=round(dk, 1), dmg=dmg, src=a.get('stealth_from'),
                        capped=dk >= sm.darkness_max - 0.5,
                        impale_gain=g, remnant_gain=sm.darkness - g, refill=a.get('refill')))
        last = t
    if sm.t < end:
        sm._advance(end - sm.t)
    return out, granted


def without_skill(xml, skill):
    """The build without the skill group whose active gem is `skill`."""
    s, e = ss.group_span(xml, skill)
    return xml[:s] + xml[e:]


def refills(sc):
    """Per Ambush: the most Darkness the HUD shows in the 1.2 s after it, before the next Stealth starts."""
    fr = sc['frames']
    for a in sc['ambushes']:
        i0 = next(i for i, f in enumerate(fr) if f[0] >= a['t'] + 0.1)
        best = 0.0
        for f in fr[i0:]:
            if f[0] > a['t'] + 1.2 or f[3]:
                break
            best = max(best, f[1])
        a['refill'] = best


def new_sim(o, path, lines=()):
    return R.make_sim(o, path, immobilise_after=None, extra_lines=list(lines))     # trash: enemies die, none Immobilised


def run(path, character, amb, enemies, kills, new_pack, end, lines=(), dk0=0.0):
    o = R.oracle(path, character, persist=False)
    try:
        return replay(new_sim(o, path, lines), amb, enemies, kills, new_pack, end, dk0)
    finally:
        o.close()


def mae(rows):
    return sum(abs(r['sim'] - r['seen']) for r in rows) / len(rows)


def summary(rows):
    d = sorted(r['dmg'] for r in rows)
    q = max(1, len(d) // 4)
    return dict(dmg=sum(d) / len(d), low=sum(d[:q]) / q, dk=sum(r['sim'] for r in rows) / len(rows),
                cap=sum(1 for r in rows if r['capped']), empty=sum(1 for r in rows if r['sim'] < 3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scenario', help='a recording read by clip_hud.py, e.g. builds/scenarios/trash-clip-20261218.json')
    ap.add_argument('--character', default=None, help="default: the recording's character")
    ap.add_argument('--new-pack', type=float, default=5.0, help='gap (s) after which the next Ambush is on a fresh pack')
    ap.add_argument('--grim-level', type=int, default=13)
    ap.add_argument('--kills', type=int, default=3, help='Engulfed kills (remnants) per Ambush (estimate from recordings)')
    ap.add_argument('--list', action='store_true', help='print every Ambush: HUD vs replay Darkness')
    a = ap.parse_args()
    sc = json.load(open(a.scenario))
    amb, end = sc['ambushes'], sc['end']
    dk0 = sc['frames'][0][1] if sc.get('frames') else 0.0
    a.character = C.resolve(a.character or sc.get('character'))
    C.require_class(a.character, 'Shadow', 'sim_trash_clip.py')
    build = C.build_path(a.character)
    base = open(build).read()
    bon = ss.current_supports(base, 'Blade of Night')
    print('Scenario: %s, %.0f-%.0f s: %d Ambushes; HUD Darkness at Ambush: mean %.1f, %d at the cap, %d below 3' % (
        sc['source'], sc['start'], end, len(amb), sum(x['before'] for x in amb) / len(amb),
        sum(1 for x in amb if x['before'] >= 29.5), sum(1 for x in amb if x['before'] < 3)))
    print('Build: %s; Blade of Night: %s' % (a.character, ' + '.join(bon)))

    refills(sc)
    one = [1.0] * len(amb)
    rows1, _ = run(build, a.character, amb, one, a.kills, a.new_pack, end, dk0=dk0)
    # Engulfed enemies the Shade echoes still find, per Ambush: the HUD refill (minus remnants) / refill with 1 enemy
    E = [min(10.0, max(0.0, (r['refill'] - r['remnant_gain']) / r['impale_gain'])) if r['impale_gain'] > 0 else 0.0
         for r in rows1]
    rows, granted = run(build, a.character, amb, E, a.kills, a.new_pack, end, dk0=dk0)
    s = summary(rows)
    print('\nCalibration: per Ambush, the Engulfed enemies the Shade echoes still hit, from how fast the HUD refills '
          '(KILLS=%d remnant(s) per Ambush assumed): mean %.1f; 0 for %d of %d Ambushes (the pack was dead)' % (
              a.kills, sum(E) / len(E), sum(1 for x in E if x < 0.25), len(E)))
    print('  check, Darkness at each Ambush: mean error %.1f; mean %.1f (HUD %.1f), %d at the cap (HUD %d), %d below 3 '
          '(HUD %d); Stealth uses the replay had to assume a kill gave back: %d' % (
              mae(rows), s['dk'], sum(x['before'] for x in amb) / len(amb), s['cap'],
              sum(1 for x in amb if x['before'] >= 29.5), s['empty'], sum(1 for x in amb if x['before'] < 3), granted))
    if a.list:
        for r, e in zip(rows, E):
            print('   %6.1f  %-12s HUD %4.1f  replay %4.1f  refill %4.1f  echoes hit %3.1f  Ambush damage %6.0f' % (
                r['t'], r['src'] or '?', r['seen'], r['sim'], r['refill'], e, r['dmg']))

    tmp = tempfile.mkdtemp(prefix='trash-', dir=os.path.join(ROOT, 'builds', 'cache'))
    variants = [('As played', build, ())]
    if 'Impale' in bon:
        for alt in [x for x in ('Rage II', 'Concentrated Area', 'Brutality II') if x not in bon][:2]:
            p = os.path.join(tmp, alt.replace(' ', '') + '.xml')
            open(p, 'w').write(ss.set_supports(base, 'Blade of Night', [alt if x == 'Impale' else x for x in bon]))
            variants.append(('Blade of Night: %s instead of Impale' % alt, p, ()))
    if 'nameSpec="Jagged Edge"' in base:      # Spirit: Grim Bargain may need Jagged Edge's Spirit
        p = os.path.join(tmp, 'noJE.xml')
        open(p, 'w').write(without_skill(base, 'Jagged Edge'))
        variants += [('- Jagged Edge', p, ()),
                     ('- Jagged Edge + Grim Bargain (level %d)' % a.grim_level, p, grim_lines(a.grim_level))]
    variants += [('+ Grim Bargain (level %d)' % a.grim_level, build, grim_lines(a.grim_level)),
                 ('+ Oath of the Brotherhood', build, OATH),
                 ('+ Grim Bargain + Oath of the Brotherhood', build, grim_lines(a.grim_level) + OATH)]
    print('\nSame timeline and enemies. Damage = one Blade of Night Ambush (with Shade echoes) to its target.')
    print('  %-46s %8s %8s %9s %8s %8s' % ('', 'mean dmg', 'vs base', 'worst 25%', 'Darkness', 'cap/<3'))
    ref = None
    try:
        for label, path, lines in variants:
            rows, _ = run(path, a.character, amb, E, a.kills, a.new_pack, end, lines, dk0)
            s = summary(rows)
            ref = ref or s
            print('  %-46s %8.0f %+7.1f%% %9.0f %8.1f %5d/%d' % (label, s['dmg'], 100 * (s['dmg'] / ref['dmg'] - 1), s['low'],
                                                            s['dk'], s['cap'], s['empty']))
    finally:
        for f in os.listdir(tmp):
            os.unlink(os.path.join(tmp, f))
        os.rmdir(tmp)
    print('\nGrim Bargain reserves 60 Spirit; Oath of the Brotherhood needs passive points (see tree tools). Remnant pickup '
          'without Oath: %d%% (rule remnant_pickup_pct).' % value('remnant_pickup_pct'))


if __name__ == '__main__':
    try:
        main()
    except R.MissingSkill as e:     # the replay is built around Shroud and Blade of Night
        sys.exit('sim_trash_clip.py: %s (the replay needs Shroud and Blade of Night)' % e)
