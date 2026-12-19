"""Where the Darkness came from in recordings read by tools/clip_hud.py: per Ambush and per minute, gains split by timing.

  conceal        within 0.4 s of a Stealth starting (Shroud's Conceal; Bloodstalker gives none)
  after Ambush   within 1.2 s after an Ambush: Impales on Engulfed enemies (Shade echoes), remnants dropped right there
  other          everything else: remnants picked up later, Impales from normal strikes / knives on Engulfed enemies
Compare two recordings that differ in one thing (e.g. with / without the Impale support) per Ambush.
A single remnant is a step of about 3 (2.0-3.9 on the HUD, tests 2026-12-18); one Impale about 1.
Darkness on the HUD is read in steps of 0.65 (one 5-pixel cell of the 30-point bar).

Usage: python3 -I tools/clip_gains.py builds/scenarios/A.json [B.json ...] [--end S] [--steps]
"""
import json, argparse, statistics as st, os


def analyse(path, end=None):
    sc = json.load(open(path))
    fr = [f for f in sc['frames'] if end is None or f[0] <= end]
    amb = [a for a in sc['ambushes'] if end is None or a['t'] <= end]
    t = [f[0] for f in fr]
    S = [f[3] for f in fr]
    d = [st.median([g[1] for g in fr[max(0, i - 2):i + 3]]) for i in range(len(fr))]   # flashes out
    starts = [t[i] for i in range(1, len(S)) if S[i] and not S[i - 1]]
    at = [a['t'] for a in amb]
    cls = {'conceal': 0.0, 'after Ambush': 0.0, 'other': 0.0}
    steps = []
    i = 1
    while i < len(d):
        if d[i] - d[i - 1] > 0.6:
            j = i
            while j + 1 < len(d) and d[j + 1] - d[j] > 0.3:
                j += 1
            g, ti = d[j] - d[i - 1], t[i]
            k = 'conceal' if any(abs(ti - s) <= 0.4 for s in starts) else (
                'after Ambush' if any(0 <= ti - a <= 1.2 for a in at) else 'other')
            cls[k] += g
            steps.append((round(ti, 1), round(g, 1), k))
            i = j + 1
        else:
            i += 1
    mins = (t[-1] - t[0]) / 60
    before = [a['before'] for a in amb]
    return dict(name=os.path.basename(path), mins=mins, n=len(amb), cls=cls, steps=steps, dk=sum(before) / len(before),
                cap=sum(1 for x in before if x >= 29.5), low=sum(1 for x in before if x < 3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scenarios', nargs='+')
    ap.add_argument('--end', type=float, default=None, help='ignore everything after S seconds (e.g. a pause menu)')
    ap.add_argument('--steps', action='store_true', help='list every gain')
    a = ap.parse_args()
    for p in a.scenarios:
        r = analyse(p, a.end)
        print('== %s: %.1f min, %d Ambushes (%.1f/min); Darkness at Ambush mean %.1f, %d at the cap, %d below 3' % (
            r['name'], r['mins'], r['n'], r['n'] / r['mins'], r['dk'], r['cap'], r['low']))
        tot = sum(r['cls'].values())
        for k, v in r['cls'].items():
            print('   %-14s %5.1f per Ambush  %5.1f per min' % (k, v / r['n'], v / r['mins']))
        print('   %-14s %5.1f per Ambush  %5.1f per min' % ('total', tot / r['n'], tot / r['mins']))
        if a.steps:
            print('   ' + ' '.join('%.1f:+%.1f%s' % (t, g, k[0]) for t, g, k in r['steps']))


if __name__ == '__main__':
    main()
