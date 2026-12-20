"""Question: which support gems are best for given skills, judged by a whole rotation (boss, or the bon trash loop)?

Candidates: support gems of tier 1..--max-tier (default 3: what a level-3 uncut support gem can become), no lineage
gems, that PoB applies to the skill (checked through PoB's own support/skill-type rules). Each skill keeps its number
of support sockets from the build (--sockets overrides); one support per category (gemFamily) per skill (game rule).

Steps, all on the full --rotation (one of the shared rotations, tools/sim/rotations.py):
  1. singles: each candidate alone on one skill (other skills keep their current supports)
  2. pairs (or the socket count): every combination of the --top best singles, per skill
  3. joint: the best --joint combinations of each skill together

Usage: python3 -I tools/support_search.py [Character] --skills "Viper Strike,Viper's Bite" --rotation necro|viper|bon|sa
       [--max-tier 3] [--top 8] [--joint 3] [--workers W]
"""
import os, re, sys, argparse, itertools, tempfile, shutil
from multiprocessing import get_context
from xml.sax.saxutils import unescape
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from sim.oracle import Oracle
from sim.engine import Sim
from sim.rules import value
from sim import rotations as R
from sim import character as C
from variant_build import gem_xml

GEMS = os.path.join(ROOT, 'vendor', 'pob', 'src', 'Data', 'Gems.lua')
SECONDS = R.SECONDS
_A = {'&apos;': "'", '&quot;': '"'}


def candidates(max_tier):
    s = open(GEMS).read()
    out = {}
    for m in re.finditer(r'\n\t\["[^"]+"\] = \{(.*?)\n\t\},', s, re.S):
        b = m.group(1)
        if 'gemType = "Support"' not in b or 'lineage = true' in b:
            continue
        tier = int(re.search(r'Tier = (\d+)', b).group(1))
        if 1 <= tier <= max_tier:
            name = re.search(r'name = "([^"]+)"', b).group(1)
            fam = re.search(r'gemFamily = "([^"]+)"', b)
            out[name] = dict(tier=tier, family=fam.group(1) if fam else name)
    return out


def group_span(xml, skill):
    """(start, end) of the skill group whose active gem is `skill`."""
    for m in re.finditer(r'<Skill [^>]*>.*?</Skill>', xml, re.S):
        g = re.search(r'nameSpec="([^"]*)"', m.group(0))
        if g and unescape(g.group(1), _A) == skill:
            return m.start(), m.end()
    raise SystemExit('skill not in build: %s' % skill)


def set_supports(xml, skill, sups):
    s, e = group_span(xml, skill)
    grp = xml[s:e]
    gems = list(re.finditer(r'<Gem [^>]*/>', grp))
    first = gems[0]
    new = grp[:first.end()] + ''.join('\n\t\t\t\t' + gem_xml(x, 1) for x in sups) + '\n\t\t\t</Skill>'
    return xml[:s] + new + xml[e:]


def current_supports(xml, skill):
    s, e = group_span(xml, skill)
    names = [unescape(n, _A) for n in re.findall(r'nameSpec="([^"]*)"', xml[s:e])]
    return names[1:]


W = {}


def _init(base_xml, tmpdir, rot, character):
    W.update(base=base_xml, tmp=tmpdir, rot=rot, char=character)


def _run(job):
    """job: tuple of (skill, tuple of supports) for the skills to change."""
    xml = W['base']
    for skill, sups in job:
        xml = set_supports(xml, skill, sups)
    fd, path = tempfile.mkstemp(suffix='.xml', dir=W['tmp'])
    with os.fdopen(fd, 'w') as f:
        f.write(xml)
    o = R.oracle(path, W['char'], persist=False)
    try:
        sm = R.make_sim(o, path)
        # supports that give the skill a cooldown (Hourglass): the rotations don't wait for cooldowns on these skills
        for skill, sups in job:
            if sups and (o.query(skill).get('Cooldown') or 0) > 0:
                return job, None, 'gives %s a cooldown (rotation would ignore it)' % skill, 0
        secs = R.ROTATIONS[W['rot']].seconds
        sm.run(R.ROTATIONS[W['rot']].policy(), secs)
        b = sm.damage_breakdown(secs)
        return job, R.measure(W['rot'], sm), b.get('poison', 0), getattr(sm, 'necrotic_damage', 0.0)   # Shadow only
    except Exception as ex:          # a support PoB or the simulator can't handle: report, don't stop
        return job, None, repr(ex)[:120], 0
    finally:
        o.close()
        os.unlink(path)


def compatible(base_xml, skills, cands, tmpdir, character):
    """{skill: [support names PoB applies to it]}: one build with a group per (skill, candidate)."""
    xml = base_xml
    groups = []
    for skill in skills:
        s, e = group_span(xml, skill)
        active = re.search(r'<Gem [^>]*/>', xml[s:e]).group(0)
        head = re.match(r'<Skill [^>]*>', xml[s:e]).group(0)
        for c in cands:
            groups.append(head + '\n\t\t\t\t' + active + '\n\t\t\t\t' + gem_xml(c, 1) + '\n\t\t\t</Skill>')
    s, e = group_span(xml, skills[-1])
    xml = xml[:e] + ''.join('\n\t\t\t' + g for g in groups) + xml[e:]
    path = os.path.join(tmpdir, 'compat.xml')
    open(path, 'w').write(xml)
    o = R.oracle(path, character, persist=False)
    try:
        info = o.info()
    finally:
        o.close()
    out = {k: set() for k in skills}
    for sk in info['skills']:
        if sk['name'] in out:
            for sup in sk.get('supports') or []:
                if sup['name'] in cands:
                    out[sk['name']].add(sup['name'])
    return {k: sorted(v) for k, v in out.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character', nargs='?', default=None, help='default: the only known character')
    ap.add_argument('--skills', required=True, help='comma-separated skill names, e.g. "Viper Strike,Viper\'s Bite"')
    ap.add_argument('--max-tier', type=int, default=3)
    ap.add_argument('--rotation', required=True, choices=list(R.ROTATIONS))
    ap.add_argument('--sockets', type=int, default=None, help='support sockets per skill (default: from the build)')
    ap.add_argument('--top', type=int, default=8)
    ap.add_argument('--joint', type=int, default=3)
    ap.add_argument('--workers', type=int, default=max(1, (os.cpu_count() or 2) - 4))
    a = ap.parse_args()
    a.character = C.resolve(a.character)
    C.require_class(a.character, R.ROTATIONS[a.rotation].cls, 'rotation %r' % a.rotation)
    build = R.build_for([a.rotation], C.build_path(a.character))
    R.check_skills([a.rotation], a.character, build)
    base = open(build).read()
    skills = [x.strip() for x in a.skills.split(',')]
    cands = candidates(a.max_tier)
    cur = {k: current_supports(base, k) for k in skills}
    sockets = {k: a.sockets or max(2, len(cur[k])) for k in skills}
    sock_note = ''
    rawdir = os.path.join(ROOT, 'builds', 'raw')       # git-ignored: absent in a fresh checkout / worktree
    raw = sorted((f for f in (os.listdir(rawdir) if os.path.isdir(rawdir) else []) if f.startswith(a.character + '-2')),
                 reverse=True)
    if raw and not a.sockets:
        import json
        d = json.load(open(os.path.join(ROOT, 'builds', 'raw', raw[0])))
        for g in (d.get('character', d).get('skills') or []):
            if g.get('typeLine') in skills:
                sockets[g['typeLine']] = len(g.get('sockets') or [])
        sock_note = ' (from the last import)'
    tmp = tempfile.mkdtemp(prefix='supports-', dir=os.path.join(ROOT, 'builds', 'cache'))
    label = R.ROTATIONS[a.rotation].label
    try:
        print('Rotation: %s' % label)
        print('Candidates: %d support gems of tier 1-%d (no lineage gems)' % (len(cands), a.max_tier))
        comp = compatible(base, skills, cands, tmp, a.character)
        for k in skills:
            print('  %s: %d sockets%s, now: %s; %d candidates PoB applies to it' % (
                k, sockets[k], sock_note, ', '.join(cur[k]) or 'none', len(comp[k])))
        ctx = get_context('forkserver')
        with ctx.Pool(a.workers, initializer=_init, initargs=(base, tmp, a.rotation, a.character)) as pool:
            def run(jobs):
                return {j: (d, p, n) for j, d, p, n in pool.imap_unordered(_run, jobs)}

            ref = run([()])[()]
            if ref[0] is None:
                sys.exit('the rotation failed with the current supports: %s' % ref[1])
            print('\nCurrent supports: %.0f damage' % ref[0]
                  + (' (poison %.0f, of which Necrotic %.0f)' % ref[1:] if ref[1] else ''))
            empty = {k: ((k, ()),) for k in skills}
            res = run(list(empty.values()))
            singles = {}
            for k in skills:
                e = res[empty[k]][0]
                jobs = [((k, (c,)),) for c in comp[k]]
                r = run(jobs)
                singles[k] = sorted(((r[j][0], j[0][1][0]) for j in jobs if r[j][0] is not None), reverse=True)
                errs = [(j[0][1][0], r[j][1]) for j in jobs if r[j][0] is None]
                print('\n== %s: one support alone (other skills keep theirs); no supports: %.0f' % (k, e))
                for d, c in singles[k][:15]:
                    print('  %-28s tier %d  %+6.1f%%' % (c, cands[c]['tier'], 100 * (d / e - 1)))
                cds = [c for c, why in errs if 'cooldown' in str(why)]
                other = [(c, why) for c, why in errs if 'cooldown' not in str(why)]
                if cds:
                    print('  left out, give the skill a cooldown the rotation can\'t respect: ' + ', '.join(cds))
                if other:
                    print('  failed: ' + '; '.join('%s (%s)' % x for x in other))
            best = {}
            for k in skills:
                top = [c for _, c in singles[k][:a.top]]
                n = min(sockets[k], len(top))
                combos = [cb for cb in itertools.combinations(top, n)
                          if len({cands[c]['family'] for c in cb}) == n]
                r = run([((k, cb),) for cb in combos])
                ranked = sorted(((r[((k, cb),)][0], cb) for cb in combos if r[((k, cb),)][0] is not None), reverse=True)
                best[k] = ranked
                print('\n== %s: best %d-support combinations (of the top %d singles; other skills keep theirs)' % (k, n, len(top)))
                for d, cb in ranked[:6]:
                    print('  %-58s %7.0f  %+6.1f%% vs current' % (' + '.join(cb), d, 100 * (d / ref[0] - 1)))
            joint = [tuple((k, cb) for k, cb in zip(skills, pick))
                     for pick in itertools.product(*[[cb for _, cb in best[k][:a.joint]] for k in skills])]
            r = run(joint)
            ranked = sorted(((r[j][0], j) for j in joint if r[j][0] is not None), reverse=True)
            print('\n== Together')
            for d, j in ranked[:5]:
                print('  %7.0f  %+6.1f%%  %s' % (d, 100 * (d / ref[0] - 1), ' | '.join('%s: %s' % (k, ' + '.join(cb)) for k, cb in j)))
            print('\nAll numbers are the measure above (bon: one Ambush\'s damage to its target; others: the whole rotation\'s damage in %d s). Supports PoB doesn\'t fully model count only as '
                  'far as PoB and the simulator handle them; speed supports value lumpily (see README).' % R.ROTATIONS[a.rotation].seconds)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
