"""Multi-character smoke test: a second character of another class next to ShadyKith.

Adds two temporary characters, ZzSmokeWitch (tests/fixtures/SmokeWitch-lvl20.xml: a level-20 Witch with Fireball and
three passives) and ZzNoViper (ShadyKith's frozen build without Viper Strike), with their own progress args and
profiles, checks that every per-character piece stays separate and that a removed skill is handled, and removes them
again (also after a failure). Also checks the game-log attribution on made-up log events.

Usage: python3 -I tests/multichar.py         (a few minutes the first time; PoB answers are cached after that)
"""
import os, sys, shutil, subprocess, traceback
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
os.chdir(ROOT)
from sim import character as C, rotations as R, rules
from sim.witch import WitchSim
import tree_value as tv
import tree_search as ts
import sync_progress as sp

NAME = 'ZzSmokeWitch'
MAIN = 'ShadyKith'
NOVIPER = 'ZzNoViper'      # ShadyKith's frozen build with the Viper Strike gem removed
FILES = [p for n in (NAME, NOVIPER)
         for p in (C.build_path(n), os.path.join(ROOT, C.progress_args_file(n)), os.path.join(C.PROFILES, n + '.json'))]
results = []


def check(label, fn):
    try:
        fn()
        results.append((label, None))
    except Exception as e:     # noqa: BLE001 - report every failure, keep going
        results.append((label, '%s: %s' % (type(e).__name__, e)))
        if os.environ.get('VERBOSE'):
            traceback.print_exc()


def raises(fn, text):
    try:
        fn()
    except SystemExit as e:
        assert text in str(e), 'message %r lacks %r' % (str(e), text)
        return
    raise AssertionError('did not refuse')


def setup():
    cleanup()
    shutil.copyfile(os.path.join(ROOT, 'tests', 'fixtures', 'SmokeWitch-lvl20.xml'), FILES[0])
    with open(FILES[1], 'w') as f:
        f.write('# test character\nenemyLevel=20\n')
    C.ensure_profile(NAME, rules={'remnant_pickup_pct': 50})
    import re
    xml = open(os.path.join(ROOT, 'tests', 'fixtures', 'ShadyKith-lvl57.xml')).read()
    xml, n = re.subn(r'\s*<Gem [^>]*nameSpec="Viper Strike"[^>]*/>', '', xml)
    assert n == 1
    open(C.build_path(NOVIPER), 'w').write(xml)
    shutil.copyfile(os.path.join(ROOT, 'tests', 'fixtures', 'progress-lvl57.args'), os.path.join(ROOT, C.progress_args_file(NOVIPER)))
    C.ensure_profile(NOVIPER, attribute='Dexterity')


def cleanup():
    for f in FILES:
        if os.path.exists(f):
            os.remove(f)


def t_resolve():
    raises(lambda: C.resolve(None), 'several characters')
    assert C.resolve(NAME) == NAME and C.resolve(MAIN) == MAIN
    raises(lambda: C.resolve('Nobody'), 'unknown character')


def t_class():
    assert C.class_info(C.build_path(NAME)) == ('Witch', None), C.class_info(C.build_path(NAME))
    assert C.attribute_choice(NAME, C.build_path(NAME)) == 'Intelligence'
    assert C.attribute_choice(MAIN, C.build_path(MAIN)) == 'Dexterity'


def t_progress_args():
    a, b = C.oracle_args(NAME), C.oracle_args(MAIN)
    assert a != b and NAME in a[0] and MAIN in b[0], (a, b)


def t_oracle_and_sim():
    o = R.oracle(C.build_path(NAME), NAME, persist=False)
    try:
        assert o.key != R.oracle(C.build_path(MAIN), MAIN, persist=False).key
        q = o.query('Fireball')
        assert (q.get('AverageDamage') or 0) > 0, q
        sm = R.make_sim(o, C.build_path(NAME))            # a Witch: the Witch simulator, no ascendancy
        assert isinstance(sm, WitchSim) and sm.reservoir is None and sm.remnant is None, type(sm)
        assert sm.max_life > 0 and sm.cast('Fireball') > 0
        assert rules.value('remnant_pickup_pct') == 50     # the Witch's profile
        raises(lambda: R.run('sa', o, C.build_path(NAME)), 'made for a Shadow')
    finally:
        o.close()
    o = R.oracle(C.build_path(MAIN), MAIN)
    try:
        R.make_sim(o, C.build_path(MAIN))
        assert rules.value('remnant_pickup_pct') == 80     # back to ShadyKith's (the default)
    finally:
        o.close()


def t_tree():
    T = ts.Tree('Witch', 'Intelligence')
    attr = [n for n, d in T.nodes.items() if '+5 to any Attribute' in ' | '.join(ts.view(d, 'Witch')[1])]
    assert attr and all('+5 to Intelligence' in T.lines[n] for n in attr[:5])
    assert tv.class_start(open(tv.TREE).read(), 'Witch') != tv.class_start(open(tv.TREE).read(), 'Shadow')
    assert tv.cache_path(C.build_path(NAME), NAME) != tv.cache_path(C.build_path(MAIN), MAIN)


def t_scripts_refuse():
    for args, text in ((['tools/sim_boss.py'], 'several characters'),
                       (['tools/sim_boss.py', NAME], 'made for a Shadow'),
                       (['tools/support_search.py', NAME, '--skills', 'Fireball', '--rotation', 'sa'], 'made for a Shadow')):
        p = subprocess.run([sys.executable, '-I'] + args, capture_output=True, text=True, timeout=300)
        assert p.returncode != 0 and text in p.stderr + p.stdout, (args, p.returncode, (p.stderr + p.stdout)[-300:])


def t_missing_skill():
    p = subprocess.run([sys.executable, '-I', 'tools/sim_boss.py', NOVIPER, '--seconds', '10'],
                       capture_output=True, text=True, timeout=900)
    out = p.stdout + p.stderr
    assert p.returncode == 0, out[-400:]
    assert 'Skipped (a skill the build does not have)' in out and 'needs Viper Strike' in out, out[-400:]
    assert 'Guide: Stealth -> knives to 20 Impales -> Shadow Assault Ambush' in out     # the others still ran
    p = subprocess.run([sys.executable, '-I', 'tools/tree_search.py', NOVIPER, '--rotation', 'viper', '--add', '1'],
                       capture_output=True, text=True, timeout=900)
    assert p.returncode != 0 and 'needs Viper Strike' in p.stdout + p.stderr, (p.stdout + p.stderr)[-400:]


def t_attribution():
    areas = {'A1': {}, 'A20': {}, 'T': {'town': True}}
    ev = [  # (time, pid, kind, data): one session, B plays, then A, then B again
        ('t01', 1, 'level', ('Bee', 'Witch', 5)),
        ('t02', 1, 'area', (5, 'A1')),          # between two Bee lines: Bee, sure
        ('t03', 1, 'level', ('Bee', 'Witch', 6)),
        ('t04', 1, 'area', (40, 'A20')),        # Bee (6) .. Ace (41): switch in between; level 40 -> Ace (gap rule)
        ('t05', 1, 'level', ('Ace', 'Shadow', 41)),
        ('t06', 1, 'area', (41, 'A20')),        # after Ace's last line: Ace or Bee; Bee (6) is too low -> Ace, sure
        ('t07', 2, 'area', (6, 'A1')),          # session without named lines: by level -> Bee
        ('t08', 2, 'area', (1, 'T')),           # towns ignored
    ]
    visits, level, klass, un = sp.attribute(ev, areas)
    got = {c: [(t, how) for t, _, _, how in v] for c, v in visits.items()}
    assert got == {'Bee': [('t02', 'sure'), ('t07', 'guess')], 'Ace': [('t04', 'sure'), ('t06', 'sure')]}, got
    assert not un


def main():
    setup()
    try:
        for name, fn in [('character resolution', t_resolve), ('class and attribute', t_class),
                         ('progress args per character', t_progress_args),
                         ('oracle, simulator and profile rules per character', t_oracle_and_sim),
                         ('tree tools per class', t_tree), ('Shadow-only scripts refuse other classes', t_scripts_refuse),
                         ('a removed skill: scripts skip its rotations, searches stop early', t_missing_skill),
                         ('game-log attribution', t_attribution)]:
            check(name, fn)
    finally:
        cleanup()
    for label, err in results:
        print('%s %s%s' % ('FAIL' if err else 'ok  ', label, '\n       ' + err if err else ''))
    failed = sum(1 for _, e in results if e)
    print('%d of %d checks failed' % (failed, len(results)) if failed else 'all %d checks pass' % len(results))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
