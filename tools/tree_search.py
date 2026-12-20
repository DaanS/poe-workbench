"""Search the passive tree for the best nodes for a rotation, within a point budget.

  --add N      add N points to your current tree (nothing is refunded)
  --respec N   N passive points in total, from scratch (class start + your allocated ascendancy nodes are kept)

How it works (ARCHITECTURE.md, tree optimisation):
 1. screening: every distinct node stat set within reach is valued on a reference tree (tools/tree_value.py);
 2. search: a budgeted connected subtree with the highest summed node value (greedy by value per point, then
    "drop a branch, regrow" improvements, from several different starts);
 3. re-value around the result and search again (--rounds; only stat sets that mattered are re-valued);
 4. exact: the final trees are simulated with real tree swaps, and compared with your current tree.
Node values are not additive (increased damage stacks, conditions interact), which is why 3 and 4 exist.

Usage: python3 -I tools/tree_search.py [Character] --rotation sa[,bon,...] [--weights 1,1] (--add N | --respec N)
              [--rounds 3] [--depth D] [--starts 6] [--exclude REGEX] [--workers W]
  --exclude REGEX   never allocate nodes with a line matching REGEX (case-insensitive), e.g. "Shade" or "Impal"
  --keystones       allow keystones (excluded by default: build-defining, and PoB can't weigh their downsides)
  --keep NAMES      with --respec: notables that must stay (comma-separated names, e.g. for mana or defence the
                    rotations can't value); they and a shortest path to them count against the budget
"""
import os, re, sys, json, time, heapq, argparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import tree_value as tv
from sim import character as C
from tree_nodes import parse, view
from sim.oracle import Oracle

class Tree:
    def __init__(self, cls, attribute, exclude=None, keystones=False):
        self.cls = cls
        self.nodes = parse(tv.TREE)
        self.adj = tv.graph(self.nodes)
        self.lines = {n: tv.node_lines(view(d, cls)[1], attribute) for n, d in self.nodes.items()}
        self.name = {n: view(d, cls)[0] for n, d in self.nodes.items()}
        self.blocked = set()
        self.keep = set()      # nodes that must stay in the tree (counted in the budget, never refunded)
        if exclude:
            rx = re.compile(exclude, re.I)
            self.blocked = {n for n, ls in self.lines.items() if any(rx.search(l) for l in ls)}
        if not keystones:   # build-defining choices (e.g. Chaos Inoculation): only with --keystones
            self.blocked |= {n for n, d in self.nodes.items() if d['keystone']}

    def walkable(self, n):
        return tv.walkable(self.nodes, n) and n not in self.blocked

    def reach(self, start, depth):
        return tv.bfs_paths(self.nodes, self.adj, list(start), depth)


def best_paths(T, S, value, budget):
    """From set S: for every node within `budget` steps, the path (new nodes) with the fewest nodes, and among
    those the highest summed value. Returns {node: (path list, path value)}."""
    best = {}
    pq = []
    for s in S:
        for v in T.adj.get(s, ()):
            if v not in S and T.walkable(v):
                heapq.heappush(pq, (1, -value.get(v, 0.0), v, (v,)))
    while pq:
        d, negval, u, path = heapq.heappop(pq)
        if u in best:
            continue
        best[u] = (list(path), -negval)
        if d >= budget:
            continue
        for v in T.adj.get(u, ()):
            if v not in S and v not in best and T.walkable(v):
                heapq.heappush(pq, (d + 1, negval - value.get(v, 0.0), v, path + (v,)))
    return best


def fill(T, S, fixed, value, budget):
    """Greedy: add the path with the best value per point until the budget is used or nothing helps."""
    S = set(S)
    while True:
        left = budget - (len(S) - len(fixed))
        if left <= 0:
            return S
        cand = best_paths(T, S, value, left)
        pick = max(((pv / len(p), pv, p) for p, pv in cand.values() if pv > 1e-9), default=None)
        if pick is None:
            return S
        S |= set(pick[2])


def score(S, fixed, value):
    return sum(value.get(n, 0.0) for n in S if n not in fixed)


def branches(T, S, fixed):
    """Removable branches: from each leaf of S (not fixed), walk inwards while the node has degree 2 in S."""
    deg = {n: sum(1 for v in T.adj.get(n, ()) if v in S) for n in S}
    out = []
    for leaf in S:
        if leaf in fixed or leaf in T.keep or deg[leaf] != 1:
            continue
        br, prev, cur = [leaf], None, leaf
        while True:
            nxt = [v for v in T.adj.get(cur, ()) if v in S and v != prev and v not in br]
            if len(nxt) != 1 or nxt[0] in fixed or nxt[0] in T.keep:
                break
            prev, cur = cur, nxt[0]
            if deg[cur] != 2:
                break
            br.append(cur)
        out.append(br)
    return out


def improve(T, S, fixed, value, budget):
    """Drop the branch whose removal + regrowth helps most, repeat until no branch helps."""
    S = set(S)
    cur = score(S, fixed, value)
    while True:
        best = None
        for br in branches(T, S, fixed):
            S2 = fill(T, S - set(br), fixed, value, budget)
            sc = score(S2, fixed, value)
            if sc > cur + 1e-6 and (best is None or sc > best[0]):
                best = (sc, S2)
        if best is None:
            return S
        cur, S = best


def search(T, fixed, value, budget, starts, base=None):
    """Greedy + improve from the `starts` best first paths; returns trees sorted by score.
    With kept nodes (T.keep): search with the points the kept nodes would cost from the start held back, then connect
    them to each result by the shortest paths from that tree (usually cheaper: the damage tree passes near them),
    and spend what's left. Connecting them first, from the start, wasted points on detours."""
    if not T.keep:
        return _search(T, fixed, value, budget, starts)
    keep, reserve = T.keep, len(connect(T, fixed, T.keep)) - len(fixed)
    T.keep = set()
    try:
        trees = _search(T, fixed, value, budget - reserve, starts)
    finally:
        T.keep = keep
    out = {}
    for S, _ in trees:
        S = improve(T, fill(T, connect(T, S, keep), fixed, value, budget), fixed, value, budget)
        out[frozenset(S)] = score(S, fixed, value)
    return sorted(out.items(), key=lambda kv: -kv[1])


def _search(T, fixed, value, budget, starts, base=None):
    base = set(fixed) if base is None else set(base)
    first = best_paths(T, base, value, budget - (len(base) - len(fixed)))
    seeds = sorted(((pv / len(p), p) for p, pv in first.values() if pv > 1e-9), reverse=True)[:starts]
    out = {}
    for _, p in [(0, [])] + seeds:
        S = improve(T, fill(T, base | set(p), fixed, value, budget), fixed, value, budget)
        out[frozenset(S)] = score(S, fixed, value)
    return sorted(out.items(), key=lambda kv: -kv[1])


def node_values(build, character, T, rot, ref_tree, fixed, cands, workers, prev=None):
    """value per node id: damage gained by adding the node's lines to ref_tree. Nodes already in ref_tree get the
    value of a second copy of their lines (a stand-in for what removing them would cost). prev: only re-value stat
    sets whose previous value was non-zero (others keep 0)."""
    sets = {}
    for n in cands:
        if n in fixed or not T.lines[n]:
            continue
        sets.setdefault(T.lines[n], []).append(n)
    if prev is not None:
        sets = {ls: ns for ls, ns in sets.items() if any(abs(prev.get(n, 0.0)) > 1e-9 for n in ns)
                or any(n in ref_tree for n in ns)}
    res = tv.screen(build, ref_tree, [(rot, ls) for ls in sets], workers, character)
    base = res[tv.job_key((rot, ()), ref_tree)]['total']
    value = {}
    for ls, ns in sets.items():
        d = res[tv.job_key((rot, ls), ref_tree)]['total'] - base
        for n in ns:
            value[n] = d
    return value, base


def exact(build, character, rots, tree):
    """Exact measures of every rotation on this tree (real tree swap), and the defence outputs."""
    tv._init(build, sorted(tree) if tree is not None else None, character)
    try:
        out = {r: tv.measure(r, tv._sim(r, ())) for r in rots}
        q = tv.W['o'].query(tv.W['o'].info()['skills'][0]['name'])    # defences: the same for every skill
        return out, {k: q.get(k) for k in tv.DEF_KEYS}
    finally:
        tv.W['o'].close()


def connect(T, base, targets):
    """base + shortest walkable paths to every target (nearest first): the cheapest way to keep them."""
    S, left = set(base), set(targets)
    while left:
        paths = tv.bfs_paths(T.nodes, T.adj, list(S), 200)
        d, t = min((len(paths[t]) if paths.get(t) is not None else 10 ** 9, t) for t in left)
        if d >= 10 ** 9:
            raise SystemExit('cannot reach kept node %s' % T.name[t])
        S |= set(paths[t])
        left -= S
    return S


def describe(T, S, fixed, value):
    added = [n for n in S if n not in fixed]
    notables = sorted((n for n in added if T.nodes[n]['notable'] or T.nodes[n]['keystone']), key=lambda n: -value.get(n, 0))
    small = [n for n in added if n not in notables]
    return notables, small


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character', nargs='?', default=None, help='default: the only known character')
    ap.add_argument('--rotation', required=True, help='one or more of %s, comma-separated' % ','.join(tv.ROTATIONS))
    ap.add_argument('--weights', default=None, help='comma-separated weights per rotation (default equal)')
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--add', type=int)
    g.add_argument('--respec', type=int)
    ap.add_argument('--rounds', type=int, default=3)
    ap.add_argument('--depth', type=int, default=None, help='how far to look for nodes (default: the budget)')
    ap.add_argument('--starts', type=int, default=6)
    ap.add_argument('--exclude', default=None)
    ap.add_argument('--keystones', action='store_true', help='allow keystones (excluded by default)')
    ap.add_argument('--keep', default=None, help='with --respec: comma-separated notable names that must stay')
    ap.add_argument('--workers', type=int, default=max(1, (os.cpu_count() or 2) - 4))
    a = ap.parse_args()
    rots = a.rotation.split(',')
    for r in rots:
        if r not in tv.ROTATIONS:
            ap.error('unknown rotation %s' % r)
    w = [float(x) for x in a.weights.split(',')] if a.weights else [1.0] * len(rots)
    w = {r: x / sum(w) for r, x in zip(rots, w)}
    character = C.resolve(a.character)
    for r in rots:
        C.require_class(character, tv.ROTATIONS[r].cls, 'rotation %r' % r)
    build = tv.R.build_for(rots, C.build_path(character))
    tv.R.check_skills(rots, character, build)
    cls, _ = C.class_info(build)
    T = Tree(cls, C.attribute_choice(character, build), a.exclude, a.keystones)
    current = set(tv.allocated_nodes(build))
    asc = {n for n in current if n in T.nodes and T.nodes[n]['asc']}
    start = {tv.class_start(open(tv.TREE).read(), cls)}
    passive = {n for n in current if n in T.nodes and not T.nodes[n]['asc']} - start
    if a.add is not None:
        fixed, budget = set(current), a.add
        print('Adding %d points to the current tree (%d passive points allocated)' % (budget, len(passive)))
    else:
        fixed, budget = start | asc, a.respec
        print('Respec: %d passive points from the class start (currently %d allocated); ascendancy kept' % (
            budget, len(passive)))
    start_tree = set(fixed)
    if a.keep:
        if a.respec is None:
            ap.error('--keep goes with --respec (with --add nothing is refunded anyway)')
        want = [x.strip() for x in a.keep.split(',') if x.strip()]
        ids = {}
        for w_ in want:
            mine = [n for n in current if T.name.get(n) == w_]
            ids[w_] = mine or [n for n in T.nodes if T.name[n] == w_ and T.nodes[n]['notable']]
            if len(ids[w_]) != 1:
                ap.error('--keep %s: %d matching nodes' % (w_, len(ids[w_])))
        T.keep = {v[0] for v in ids.values()}
        start_tree = connect(T, fixed, T.keep)
        print('Kept: %s (%d points including the paths to them)' % (', '.join(want), len(start_tree) - len(fixed)))
    if a.exclude:
        print('Excluding nodes matching /%s/' % a.exclude)
    if not a.keystones:
        print('Keystones excluded (--keystones to allow)')
    depth = a.depth or budget
    print('Objective: %s' % ' + '.join('%.0f%% x (%% gain in %s)' % (w[r] * 100, r) for r in rots))
    for r in rots:
        print('  %s: %s' % (r, tv.ROTATIONS[r][0]))
    print()

    ref = sorted(start_tree) if a.respec is not None else None    # round 1 reference tree (None = build's own)
    value, prev, best = None, {}, None
    history = []
    for rnd in range(1, a.rounds + 1):
        reach = T.reach(fixed if ref is None else set(ref), depth)
        cands = set(reach) | (set(ref) if ref is not None else set())
        print('Round %d: valuing nodes around %s' % (rnd, 'the current tree' if ref is None else
                                                    'a %d-node tree' % len(ref)), flush=True)
        value = {}
        for r in rots:     # combined value = weighted relative gain
            v, base = node_values(build, character, T, r, ref, fixed, cands, a.workers, prev.get(r))
            prev[r] = v
            for n, x in v.items():
                value[n] = value.get(n, 0.0) + w[r] * x / base
        res = search(T, fixed, value, budget, a.starts)
        S, sc = res[0]
        print('  best tree: estimated %+.1f%% (weighted) over the reference; %d alternatives' % (sc * 100, len(res) - 1))
        history.append(res[:3])
        if best is not None and S == best:
            break
        best = S
        ref = sorted(S)

    print('\nExact simulation (real tree swaps):', flush=True)
    cur, cur_def = exact(build, character, rots, None)
    print('  current tree: ' + ', '.join('%s %.0f' % (r, cur[r]) for r in rots))
    seen = set()
    rows = []
    for res in history[::-1]:
        for S, _ in res:
            if S in seen:
                continue
            seen.add(S)
            m, d = exact(build, character, rots, S)
            rows.append((sum(w[r] * (m[r] / cur[r] - 1) for r in rots), S, d, m))
    rows.sort(key=lambda r: -r[0])
    shown, uniq = set(), []
    for row in rows:   # trees that differ only in which equivalent node they path through look identical
        sig = (round(row[0], 4), tuple(sorted(T.name[n] for n in row[1] if n not in fixed)))
        if sig not in shown:
            shown.add(sig)
            uniq.append(row)
    rows = uniq
    for i, (sc, S, d, m) in enumerate(rows[:3]):
        notables, small = describe(T, S, fixed, value)
        print('\n#%d  weighted %+.1f%% vs current tree, %d points' % (i + 1, sc * 100, len(S) - len(fixed)))
        for r in rots:
            print('  %-6s %.0f (%+.1f%%)' % (r, m[r], (m[r] / cur[r] - 1) * 100))
        print('  notables: ' + ', '.join(T.name[n] for n in notables))
        smalls = {}
        for n in small:
            k = T.name[n]
            smalls[k] = smalls.get(k, 0) + 1
        print('  small nodes: ' + ', '.join('%s x%d' % kv if kv[1] > 1 else kv[0] for kv in sorted(smalls.items())))
        dd = ['%s %+d' % (k, (d[k] or 0) - (cur_def[k] or 0)) for k in ('Life', 'EnergyShield', 'Evasion', 'Mana',
              'FireResist', 'ColdResist', 'LightningResist', 'ChaosResist') if abs((d[k] or 0) - (cur_def[k] or 0)) >= 1]
        print('  vs current tree: ' + (', '.join(dd) if dd else 'no defence change'))
        if a.respec is not None:
            gone = [T.name[n] for n in passive - S if T.nodes[n]['notable'] or T.nodes[n]['keystone']]
            print('  refunded notables: ' + (', '.join(gone) if gone else 'none') +
                  '; %d of your passive points stay' % len(passive & S))
        cond = sorted({l for n in notables for l in T.lines[n] if re.search(r'Recently|while|if you|on Low Life|Full Life', l)})
        if cond:
            print('  conditional lines (check the condition fits how you play):')
            for l in cond:
                print('    ' + l)
    print('\nIds of the best tree (for --tree checks): ' + ','.join(str(n) for n in sorted(rows[0][1])))


if __name__ == '__main__':
    main()
