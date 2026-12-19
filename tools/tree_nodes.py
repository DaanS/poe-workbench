"""Resolve PoB2 passive node ids to names/stats, applying class-specific switchable nodes.
Usage: python3 -I tree_nodes.py tree.lua <Class> <comma-separated ids> [frontier]
"""
import sys, re
from collections import deque

def parse(path):
    txt = open(path).read()
    i = txt.index('\n\tnodes={')
    end = re.compile(r'\n\t\},?\n').search(txt, i + 1).start()
    blocks = re.split(r'\n\t\t\[(\d+)\]=\{', txt[i:end])
    nodes = {}
    for k in range(1, len(blocks), 2):
        b = blocks[k + 1]
        def field(name, src):
            m = re.search(r'\n\t\t\t' + name + r'="([^"]*)"', src)
            return m.group(1) if m else ''
        def stats(src, indent):
            m = re.search(r'\n' + indent + r'stats=\{(.*?)\n' + indent + r'\}', src, re.S)
            return [s.replace('\\n', ' | ') for s in re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1))] if m else []
        c = re.search(r'\n\t\t\tconnections=\{(.*?)\n\t\t\t\}', b, re.S)
        opts = {}
        om = re.search(r'\n\t\t\toptions=\{(.*?)\n\t\t\t\}', b, re.S)
        if om:
            for cls, ob in re.findall(r'\n\t\t\t\t(\w+)=\{(.*?)\n\t\t\t\t\}', om.group(1), re.S):
                nm = re.search(r'name="([^"]*)"', ob)
                opts[cls] = dict(name=nm.group(1) if nm else '?', stats=stats(ob, '\t\t\t\t\t'))
        nodes[int(blocks[k])] = dict(
            name=field('name', b) or '?', stats=stats(b, '\t\t\t'),
            conns=[int(x) for x in re.findall(r'id=(-?\d+)', c.group(1))] if c else [],
            asc=field('ascendancyName', b), opts=opts,
            notable='isNotable=true' in b, keystone='isKeystone=true' in b)
    return nodes

def view(n, cls):
    o = n['opts'].get(cls)
    return (o['name'], o['stats'], True) if o else (n['name'], n['stats'], False)

if __name__ == '__main__':
    nodes = parse(sys.argv[1]); cls = sys.argv[2]
    ids = [int(x) for x in sys.argv[3].split(',')]
    for i in ids:
        name, st, sw = view(nodes[i], cls)
        tag = 'KEY' if nodes[i]['keystone'] else ('NOT' if nodes[i]['notable'] else '   ')
        print(i, tag, ('[%s variant] ' % cls) if sw else '', name, '::', ' / '.join(st))
    if len(sys.argv) > 4:
        alloc = set(ids); adj = {}
        for k, d in nodes.items():
            for c in d['conns']:
                adj.setdefault(k, set()).add(c); adj.setdefault(c, set()).add(k)
        dist = {n: 0 for n in alloc}; q = deque(alloc)
        while q:
            u = q.popleft()
            if dist[u] >= 4: continue
            for v in adj.get(u, ()):
                if v not in dist and v in nodes and not nodes[v]['asc'] and 'Mastery' not in nodes[v]['name']:
                    dist[v] = dist[u] + 1; q.append(v)
        print('\n--- unallocated notables within 4 steps ---')
        for v, d in sorted(dist.items(), key=lambda x: x[1]):
            if d and (nodes[v]['notable'] or nodes[v]['keystone']):
                name, st, sw = view(nodes[v], cls)
                print(d, v, ('[%s] ' % cls) if sw else '', name, '::', ' / '.join(st))
