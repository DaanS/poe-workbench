"""Write a copy of a PoB build with another passive tree (e.g. a tree_search.py result).

Usage: python3 -I tools/write_tree_build.py <build.xml> <comma-separated node ids> <out.xml>

Keeps class, ascendancy, items, skills and config. New "+5 to any Attribute" nodes become Dexterity (as in the
search); jewel socket entries for sockets no longer allocated are dropped (that jewel then does nothing).
"""
import os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from tree_nodes import parse
TREE = os.path.join(ROOT, 'vendor', 'pob', 'src', 'TreeData', '1_0', 'tree.lua')


def main():
    src, ids, out = sys.argv[1], sys.argv[2], sys.argv[3]
    ids = [int(x) for x in ids.split(',') if x.strip()]
    keep = set(ids)
    nodes = parse(TREE)
    xml = open(src).read()
    m = re.search(r'<Spec [^>]*>.*?</Spec>', xml, re.S)
    spec = m.group(0)
    spec = re.sub(r'(<Spec [^>]*\bnodes=")[^"]*"', lambda x: x.group(1) + ','.join(map(str, sorted(ids))) + '"', spec, count=1)
    spec = re.sub(r'\s*<URL>.*?</URL>', '', spec, flags=re.S)     # legacy tree URL: the nodes attribute is the tree
    spec = re.sub(r'\s*<Socket itemId="\d+" nodeId="(\d+)"/>',
                  lambda x: x.group(0) if int(x.group(1)) in keep else '', spec)
    am = re.search(r'<AttributeOverride dexNodes="([^"]*)" intNodes="([^"]*)" strNodes="([^"]*)"/>', spec)
    if am:
        lists = [[int(v) for v in g.split(',') if v] for g in am.groups()]
        chosen = set().union(*lists)
        dex, intl, stren = ([v for v in l if v in keep] for l in lists)
        dex += [n for n in ids if n in nodes and nodes[n]['name'] == 'Attribute' and n not in chosen]
        spec = spec.replace(am.group(0), '<AttributeOverride dexNodes="%s" intNodes="%s" strNodes="%s"/>' % (
            ','.join(map(str, sorted(dex))), ','.join(map(str, intl)), ','.join(map(str, stren))))
    open(out, 'w').write(xml[:m.start()] + spec + xml[m.end():])
    print('wrote %s (%d nodes)' % (out, len(ids)))


if __name__ == '__main__':
    main()
