"""Which notables near the Shadow start have lines that neither PoB nor the simulator models?

Lists every notable / keystone within --depth steps of the class start (Shadow variants of switchable nodes),
plus the class's ascendancy notables, and classifies each line:
  ok       PoB parses it fully          partial  PoB parses part of it (the rest is ignored)
  sim      the simulator reads it        none     ignored by both
Only lines touching our mechanics (keywords below) are shown unless --all.

Usage: python3 -I tools/scan_unmodelled.py [Character] [--class X] [--ascendancy Y] [--depth 25] [--all]
(class and ascendancy default to the character's; KEYWORDS are the Shadow's mechanics: use --all for other builds)
"""
import os, re, sys, argparse, subprocess, tempfile
from collections import deque
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from tree_nodes import parse, view
from sim import character as C

TREE = os.path.join(ROOT, 'vendor', 'pob', 'src', 'TreeData', '1_0', 'tree.lua')
KEYWORDS = r'shade|impal|stealth|ambush|darkness|rage|poison|dagger|engulf|projectile|cooldown|high alert|prey|' \
           r'deathtouch|remnant|strike|shadow|evasion|blind|chaos|ailment|extract|knives|trap'
# lines the simulator reads itself (tools/sim/engine.py _init_darkness)
SIM = [r'^\+\d+ to Maximum Darkness$', r'^\d+% (increased|reduced) maximum Darkness$',
       r'^(Ambushing )?Skills that consume Darkness count as consuming \d+% (increased|reduced) amount of Darkness$',
       r'^Gain \d+ Darkness when you enter Stealth$']


def class_start(txt, cls):
    for i in [m.start() for m in re.finditer('classesStart', txt)]:
        blk = txt[txt.rfind('\n\t\t[', 0, i):i + 200]
        if cls in blk:
            return int(re.match(r'\n\t\t\[(\d+)\]', blk).group(1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character', nargs='?', default=None, help='default: the only known character')
    ap.add_argument('--class', dest='cls', default=None, help="default: the character's class")
    ap.add_argument('--ascendancy', default=None, help="default: the character's ascendancy")
    ap.add_argument('--depth', type=int, default=25)
    ap.add_argument('--all', action='store_true', help='show every ignored line, not only mechanic-related ones')
    a = ap.parse_args()
    a.character = C.resolve(a.character)
    build = C.build_path(a.character)
    cls, asc = C.class_info(build)
    a.cls, a.ascendancy = a.cls or cls, a.ascendancy or asc
    nodes = parse(TREE)
    start = class_start(open(TREE).read(), a.cls)
    adj = {}
    for k, d in nodes.items():
        for c in d['conns']:
            adj.setdefault(k, set()).add(c)
            adj.setdefault(c, set()).add(k)
    dist = {start: 0}
    q = deque([start])
    while q:
        u = q.popleft()
        for v in adj.get(u, ()):
            if v in nodes and v not in dist and not nodes[v]['asc'] and 'Mastery' not in nodes[v]['name']:
                dist[v] = dist[u] + 1
                q.append(v)
    picked = [(d, n) for n, d in dist.items() if 0 < d <= a.depth and (nodes[n]['notable'] or nodes[n]['keystone'])]
    picked += [(0, n) for n, d in nodes.items() if d['asc'] == a.ascendancy and d['notable']]
    lines = {}
    for d, n in picked:
        name, stats, _ = view(nodes[n], a.cls)
        for st in stats:
            for ln in st.split(' | '):
                lines.setdefault(ln.strip(), []).append((d, n, name))
    # one PoB run classifies every line
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, dir=os.environ.get('CLAUDE_JOB_DIR', None) and
                                     os.path.join(os.environ['CLAUDE_JOB_DIR'], 'tmp')) as f:
        f.write('\n'.join(lines) + '\n')
        path = f.name
    try:
        out = subprocess.run(['bash', 'tools/pob_headless.sh', build, '--parse-file=' + path],
                             cwd=ROOT, capture_output=True, text=True).stdout
    finally:
        os.unlink(path)
    status = {}
    for row in out.splitlines():
        if row.startswith('PARSE\t'):
            _, st, mods, ln = row.split('\t', 3)
            status[ln] = (st, mods)
    rows = []
    for ln, where in lines.items():
        st, mods = status.get(ln, ('none', ''))
        if any(re.search(p, ln) for p in SIM):
            st = 'sim'
        if st in ('none', 'partial') and (a.all or re.search(KEYWORDS, ln, re.I)):
            for d, n, name in where:
                rows.append((d, name, n, st, ln))
    counts = {}
    for st, _ in status.values():
        counts[st] = counts.get(st, 0) + 1
    print('%d notables/keystones within %d steps of the %s start + %s ascendancy; %d distinct lines: %s' % (
        len(picked), a.depth, a.cls, a.ascendancy, len(lines), ', '.join('%s %d' % kv for kv in sorted(counts.items()))))
    print('Mechanic-related lines PoB ignores (fully or partly) and the simulator does not read:\n')
    for d, name, n, st, ln in sorted(rows):
        print('%3s  %-28s %-7s %s' % (d if d else 'asc', name[:28], st, ln))


if __name__ == '__main__':
    main()
