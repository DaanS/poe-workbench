"""Value passive tree nodes for a rotation: how much more damage does each node's stat set add?

Every distinct stat set (nodes with identical lines share one value) within --depth steps of the reference tree is
added to the reference tree as extra lines (PoB custom modifiers + the simulator's own line reader) and the rotation
is re-simulated. This is the screening step of the tree optimiser (ARCHITECTURE.md); the exact check uses real
tree swaps.

  value      30 s rotation damage gained by adding just this node's lines (%)
  path       nodes you'd need to allocate to reach it (shortest path from the reference tree, incl. the node)
  path val   value of the whole path's lines together (%), per point = path val / path

Usage: python3 -I tools/tree_value.py [Character] [--rotation sa|viper|all] [--depth 8] [--workers 12]
                                      [--top 40] [--all-nodes]
Results are cached in builds/cache/treevalue-*.json (same key as the oracle cache + rotation).
"""
import os, re, sys, json, time, argparse, hashlib
from collections import deque
from multiprocessing import Pool
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from tree_nodes import parse, view
from sim.oracle import Oracle
from sim import jsonfile
from sim.engine import Sim
from sim.rules import value
from sim.buildinfo import supports_from_build, jagged_edge_shard_cap
from sim import rotations as R
from sim import character as C

TREE = os.path.join(ROOT, 'vendor', 'pob', 'src', 'TreeData', '1_0', 'tree.lua')
# the shared rotations (sim/rotations.py); kept as names here for the tree tools
SECONDS, ROTATIONS, measure = R.SECONDS, R.ROTATIONS, R.measure
DEF_KEYS = ['Life', 'EnergyShield', 'Evasion', 'Armour', 'Mana', 'Spirit', 'FireResist', 'ColdResist',
            'LightningResist', 'ChaosResist', 'Str', 'Dex', 'Int', 'MovementSpeedMod']


def node_lines(stats, attribute='Dexterity'):
    """A node's lines; "+5 to any Attribute" valued as `attribute` (the character's choice, character.py)."""
    out = []
    for st in stats:
        for ln in st.split(' | '):
            ln = ln.strip()
            out.append('+5 to %s' % attribute if ln == '+5 to any Attribute' else ln)
    return tuple(out)


# ---------------- worker ----------------
W = {}


def _init(build, tree, character):
    """Worker setup: an oracle for `build` (the character's build or a variant) on `tree` (None = the build's)."""
    W['build'] = build
    W['rec'] = []
    W['o'] = R.oracle(build, character, persist=False, record=W['rec'])
    W['o'].set_tree(tree, C.attribute_choice(character, build))
    W['base'] = {}


def _sim(rot, lines):
    return R.run(rot, W['o'], W['build'], extra_lines=lines)


def _strip(r):
    return {k: v for k, v in r.items() if k not in DEF_KEYS and k != 'id'}


def _base(rot):
    if rot not in W['base']:
        del W['rec'][:]
        sm = _sim(rot, ())
        # filter probes: per skill, the plainest and the most "stateful" config the rotation used
        per = {}
        for q in W['rec']:
            per.setdefault((q['skill'], q['statSet']), []).append(q['config'])
        probes = []
        for (sk, ss), cfgs in per.items():
            score = lambda c: sum(1 for k, v in c.items() if k != 'customMods' and v not in (False, 0, None, ''))
            for c in {json.dumps(min(cfgs, key=score), sort_keys=True), json.dumps(max(cfgs, key=score), sort_keys=True)}:
                probes.append((sk, ss, json.loads(c)))
        base_out = [_strip(W['o'].query(sk, ss, **c)) for sk, ss, c in probes]
        W['base'][rot] = (measure(rot, sm), probes, base_out)
    return W['base'][rot]


def _value(job):
    rot, lines = job
    total, probes, base_out = _base(rot)
    extra = '\n'.join(lines)
    sim_read = False
    for ln in lines:
        if Sim.reads_line(ln):
            sim_read = True
    changed = sim_read
    defence = None
    for (sk, ss, c), b in zip(probes, base_out):
        c2 = dict(c)
        c2['customMods'] = '\n'.join(x for x in (extra, c.get('customMods', '')) if x)
        r = W['o'].query(sk, ss, **c2)
        if defence is None:
            defence = {k: r.get(k) for k in DEF_KEYS}
        if _strip(r) != b:
            changed = True
            break
    if not changed:
        return job, dict(total=total, filtered=True, defence=defence, chance={})
    sm = _sim(rot, lines)
    if defence is None:
        r = W['o'].query(probes[0][0], probes[0][1], customMods=extra)
        defence = {k: r.get(k) for k in DEF_KEYS}
    return job, dict(total=measure(rot, sm), filtered=False, defence=defence, chance=sm.chance_triggers)


# ---------------- screening with a cache ----------------
def cache_path(build, character):
    o = R.oracle(build, character, persist=False)
    h = hashlib.sha256((o.key + repr(SECONDS) + C.attribute_choice(character, build)
                        + json.dumps(C.profile(character)['rules'], sort_keys=True)).encode())
    for f in sorted(os.listdir(os.path.join(ROOT, 'tools', 'sim'))) + ['../tree_value.py']:
        if f.endswith('.py'):   # simulator, rotations or this valuation changed -> new values
            h.update(open(os.path.join(ROOT, 'tools', 'sim', f), 'rb').read())
    return os.path.join(ROOT, 'builds', 'cache', 'treevalue-%s.json' % h.hexdigest()[:16])


def tree_key(tree):
    return None if tree is None else hashlib.sha256(repr(tuple(sorted(tree))).encode()).hexdigest()[:16]


def job_key(job, tree):
    return json.dumps([job[0], list(job[1])] + ([tree_key(tree)] if tree is not None else []))


def screen(build, tree, jobs, workers, character, quiet=False):
    """Simulate every (rotation, extra lines) job on `tree` (None = the build's tree). Returns {job_key: result};
    results are cached on disk."""
    cpath = cache_path(build, character)
    cache = jsonfile.load(cpath)
    jobs = sorted(set(jobs) | {(j[0], ()) for j in jobs})
    todo = [j for j in jobs if job_key(j, tree) not in cache]
    if not quiet:
        print('  screening: %d jobs, %d to compute with %d workers' % (len(jobs), len(todo), workers), flush=True)
    t0 = time.time()
    if todo:
        with Pool(min(workers, len(todo)), initializer=_init, initargs=(build, tree, character)) as pool:
            for i, (job, res) in enumerate(pool.imap_unordered(_value, todo, chunksize=2)):
                cache[job_key(job, tree)] = res
                if (i + 1) % 100 == 0 or i + 1 == len(todo):
                    if not quiet:
                        print('    %d/%d  %.0fs' % (i + 1, len(todo), time.time() - t0), flush=True)
                    jsonfile.save(cpath, cache)
    return {job_key(j, tree): cache[job_key(j, tree)] for j in jobs}


def allocated_nodes(build):
    xml = open(build).read()
    return [int(x) for x in re.search(r'<Spec [^>]*nodes="([^"]*)"', xml).group(1).split(',')]


# ---------------- main ----------------
def class_start(txt, cls):
    for i in [m.start() for m in re.finditer('classesStart', txt)]:
        blk = txt[txt.rfind('\n\t\t[', 0, i):i + 200]
        if cls in blk:
            return int(re.match(r'\n\t\t\[(\d+)\]', blk).group(1))


def graph(nodes):
    adj = {}
    for k, d in nodes.items():
        for c in d['conns']:
            if c in nodes:
                adj.setdefault(k, set()).add(c)
                adj.setdefault(c, set()).add(k)
    return adj


def walkable(nodes, n):
    d = nodes[n]
    return not d['asc'] and 'Mastery' not in d['name']


def bfs_paths(nodes, adj, allocated, depth):
    """Shortest path (list of unallocated nodes, ending at the node) from the allocated set to every node."""
    prev = {n: None for n in allocated}
    dist = {n: 0 for n in allocated}
    q = deque(allocated)
    while q:
        u = q.popleft()
        if dist[u] >= depth:
            continue
        for v in adj.get(u, ()):
            if v not in dist and walkable(nodes, v):
                dist[v] = dist[u] + 1
                prev[v] = u
                q.append(v)
    paths = {}
    for n in dist:
        if dist[n] == 0:
            continue
        p, x = [], n
        while x is not None and dist[x] > 0:
            p.append(x)
            x = prev[x]
        paths[n] = p[::-1]
    return paths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character', nargs='?', default=None, help='default: the only known character')
    ap.add_argument('--rotation', default='all')
    ap.add_argument('--depth', type=int, default=8)
    ap.add_argument('--workers', type=int, default=max(1, (os.cpu_count() or 2) - 4))
    ap.add_argument('--top', type=int, default=40)
    ap.add_argument('--all-nodes', action='store_true', help='list small nodes too, not only notables / keystones')
    a = ap.parse_args()
    character = C.resolve(a.character)
    build = C.build_path(character)
    xml = open(build).read()
    cls, _ = C.class_info(build)
    attribute = C.attribute_choice(character, build)
    allocated = [int(x) for x in re.search(r'<Spec [^>]*nodes="([^"]*)"', xml).group(1).split(',')]
    nodes = parse(TREE)
    adj = graph(nodes)
    paths = bfs_paths(nodes, adj, [n for n in allocated if n in nodes and not nodes[n]['asc']], a.depth)
    lines_of = {n: node_lines(view(nodes[n], cls)[1], attribute) for n in set(paths) | {x for p in paths.values() for x in p}}
    rots = [r for r in ROTATIONS if ROTATIONS[r].cls == cls] if a.rotation == 'all' else [a.rotation]
    for r in rots:
        C.require_class(character, ROTATIONS[r].cls, 'rotation %r' % r)
    build = R.build_for(rots, build)
    R.check_skills(rots, character, build)

    # jobs: every distinct single-node stat set, and every notable's whole path
    targets = [n for n in paths if a.all_nodes or nodes[n]['notable'] or nodes[n]['keystone']]
    jobs = set()
    for r in rots:
        for n in paths:
            jobs.add((r, lines_of[n]))
        for n in targets:
            jobs.add((r, tuple(l for x in paths[n] for l in lines_of[x])))
    print('%d nodes within %d steps; %d distinct jobs over %d rotation(s)' % (len(paths), a.depth, len(jobs), len(rots)))
    res = screen(build, None, list(jobs) + [(r, ()) for r in rots], a.workers, character)
    jk = lambda j: job_key(j, None)
    cache = res

    for r in rots:
        base = cache[jk((r, ()))]
        bt = base['total']
        print('\n== %s ==\nreference: current tree, %.0f damage in %ds' % (ROTATIONS[r][0], bt, ROTATIONS[r].seconds))
        rows = []
        for n in targets:
            v = cache[jk((r, lines_of[n]))]
            pv = cache[jk((r, tuple(l for x in paths[n] for l in lines_of[x])))]
            own = (v['total'] / bt - 1) * 100
            pval = (pv['total'] / bt - 1) * 100
            rows.append((pval / len(paths[n]), own, pval, n, v, pv))
        rows.sort(reverse=True)
        print('%-30s %6s %5s %8s %8s  %s' % ('node', 'value', 'path', 'path val', '/point', 'notes'))
        for per, own, pval, n, v, pv in rows[:a.top]:
            notes = []
            if pv['chance']:
                notes.append('chance: ' + ', '.join('%s ~%.1f' % kv for kv in pv['chance'].items()))
            d0 = base['defence'] or {}
            dd = pv['defence'] or {}
            for k in ('Life', 'EnergyShield', 'Evasion'):
                if d0.get(k) is not None and dd.get(k) is not None and abs(dd[k] - d0[k]) >= 1:
                    notes.append('%s %+d' % (k, dd[k] - d0[k]))
            print('%-30s %+5.1f%% %5d %+7.1f%% %+7.2f%%  %s' % (view(nodes[n], cls)[0][:30], own, len(paths[n]), pval, per,
                                                               '; '.join(notes)))


if __name__ == '__main__':
    main()
