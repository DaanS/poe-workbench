"""Short summary of a PoB build file, and what changed against an older copy.

Usage: python3 -I tools/build_summary.py builds/<Name>.xml [older.xml]
"""
import re, sys
from xml.sax.saxutils import unescape


def info(path):
    x = open(path).read()
    b = re.search(r'<Build [^>]*>', x).group(0)
    level = re.search(r'level="(\d+)"', b)
    asc = re.search(r'ascendClassName="([^"]*)"', b)
    spec = re.search(r'<Spec [^>]*\bnodes="([^"]*)"', x)
    nodes = {int(n) for n in spec.group(1).split(',') if n} if spec else set()
    gems = {}
    for g in re.findall(r'<Gem [^>]*>', x):
        name = unescape(re.search(r'nameSpec="([^"]*)"', g).group(1), {'&apos;': "'", '&quot;': '"'})
        lv = int(re.search(r'level="(\d+)"', g).group(1))
        q = re.search(r'quality="(\d+)"', g)
        key = name
        i = 2
        while key in gems:              # the same support in several groups
            key = '%s #%d' % (name, i); i += 1
        gems[key] = (lv, int(q.group(1)) if q else 0)
    return dict(level=int(level.group(1)) if level else 0, asc=asc.group(1) if asc else '', nodes=nodes, gems=gems)


def main():
    new = info(sys.argv[1])
    print('level %d %s; %d passive nodes allocated (incl. class start and ascendancy)' % (
        new['level'], new['asc'], len(new['nodes'])))
    actives = [(k, v) for k, v in new['gems'].items() if v[0] > 1 and '#' not in k]
    print('skill gems: ' + ', '.join('%s %d' % (k, v[0]) for k, v in sorted(actives)))
    if len(sys.argv) > 2:
        old = info(sys.argv[2])
        ch = []
        if old['level'] != new['level']:
            ch.append('level %d -> %d' % (old['level'], new['level']))
        add, rem = new['nodes'] - old['nodes'], old['nodes'] - new['nodes']
        if add or rem:
            ch.append('passives: +%d / -%d nodes' % (len(add), len(rem)))
        for k in sorted(set(new['gems']) | set(old['gems'])):
            a, b = old['gems'].get(k), new['gems'].get(k)
            if a is None:
                ch.append('new gem: %s %d' % (k, b[0]))
            elif b is None:
                ch.append('gem removed: %s' % k)
            elif a != b:
                ch.append('%s: level %d -> %d%s' % (k, a[0], b[0], '' if a[1] == b[1] else ', quality %d -> %d' % (a[1], b[1])))
        print('changed since the last refresh: ' + ('; '.join(ch) if ch else 'nothing in level, passives or gems'))


if __name__ == '__main__':
    main()
