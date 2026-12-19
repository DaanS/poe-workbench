"""Regression test: every shared rotation on a frozen copy of the build must give the stored numbers.

Runs each rotation in tools/sim/rotations.py on tests/fixtures/ (Shadow: ShadyKith's build, necrotic variant and
progress args frozen on 2026-12-19, level 57; Witch: the planning Blood Mage, level 40) and compares the measure, the
total over the rotation's fight length and the damage per action with tests/golden.json.
The simulator is deterministic, so any difference means the engine, a rotation, a rule or PoB changed.
If the change is intended, re-record and say so: python3 -I tests/golden.py --record

Usage: python3 -I tests/golden.py [--record] [rotation ...]
The first run starts PoB for each rotation (about a minute); later runs use the oracle cache (seconds).
"""
import os, sys, json, argparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from sim import rotations as R

FIX = os.path.join('tests', 'fixtures')
BUILD = os.path.join(FIX, 'ShadyKith-lvl57.xml')
NECRO = os.path.join(FIX, 'ShadyKith-lvl57-necrotic.xml')
ARGS = ['@' + os.path.join(FIX, 'progress-lvl57.args'), 'enemyIsBoss=None']
# Witch rotations: a planning Blood Mage (level 40, Blood Barbs + Vitality Siphon + Sanguine Tides, Bone Cage as the
# payoff skill), enemy level 40, no quest rewards
WITCH = os.path.join(FIX, 'BloodMage-lvl40.xml')
WITCH_ARGS = ['enemyIsBoss=None', 'enemyLevel=40']
GOLDEN = os.path.join(ROOT, 'tests', 'golden.json')
REL = 1e-6     # deterministic: only float noise is tolerated


def run(key):
    rot = R.ROTATIONS[key]
    if rot.cls == 'Witch':
        build, args = WITCH, WITCH_ARGS
    else:
        build, args = (NECRO if rot.needs_necrotic else BUILD), ARGS
    o = R.oracle(build, None, args)
    try:
        sm = R.run(key, o, build)
        by_action = {}
        for (_, act, dmg, _, _) in sm.log:
            by_action[act] = round(by_action.get(act, 0) + dmg, 1)
        return dict(measure=R.measure(key, sm), total=sm.damage_by(rot.seconds), actions=len(sm.log), by_action=by_action)
    finally:
        o.close()


def close(a, b):
    return abs(a - b) <= REL * max(1.0, abs(a), abs(b))


def compare(key, got, want):
    errs = []
    for k in ('measure', 'total', 'actions'):
        if not close(got[k], want[k]):
            errs.append('%s %s -> %s' % (k, want[k], got[k]))
    for act in sorted(set(got['by_action']) | set(want['by_action'])):
        g, w = got['by_action'].get(act, 0), want['by_action'].get(act, 0)
        if abs(g - w) > 0.11 + REL * max(abs(g), abs(w)):
            errs.append('%s: %s -> %s' % (act, w, g))
    return errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--record', action='store_true')
    ap.add_argument('keys', nargs='*')
    a = ap.parse_args()
    os.chdir(ROOT)
    golden = json.load(open(GOLDEN)) if os.path.exists(GOLDEN) else {}
    keys = a.keys or list(R.ROTATIONS)
    failed = 0
    for key in keys:
        got = run(key)
        if a.record:
            golden[key] = got
            print('recorded %-16s measure %.1f' % (key, got['measure']))
            continue
        if key not in golden:
            print('NEW   %-16s (no stored values; run with --record)' % key)
            failed += 1
            continue
        errs = compare(key, got, golden[key])
        print('%s %-16s measure %.1f%s' % ('FAIL ' if errs else 'ok   ', key, got['measure'],
                                           ''.join('\n        ' + e for e in errs[:12])))
        failed += bool(errs)
    if a.record:
        with open(GOLDEN, 'w') as f:
            json.dump(golden, f, indent=1, sort_keys=True)
        return 0
    print('%d of %d rotations differ' % (failed, len(keys)) if failed else 'all %d rotations match' % len(keys))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
