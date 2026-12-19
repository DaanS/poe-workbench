"""Print the game's description text for PoB stat ids.
Usage: python3 -I tools/stat_text.py <PoB src/Data/StatDescriptions dir> stat_id [stat_id ...]"""
import sys, re, glob, os
d = sys.argv[1]
want = sys.argv[2:]
for f in sorted(glob.glob(os.path.join(d, '*.lua')) + glob.glob(os.path.join(d, '*', '*.lua'))):
    s = open(f, errors='replace').read()
    for entry in re.split(r'\n\t\[\d+\]=\{', s):
        stats = re.search(r'\n\t\tstats=\{(.*?)\n\t\t\}', entry, re.S)
        if not stats:
            continue
        ids = re.findall(r'"([^"]+)"', stats.group(1))
        hit = [w for w in want if w in ids]
        if hit:
            texts = re.findall(r'text="((?:[^"\\]|\\.)*)"', entry)
            print('== %s  [%s]' % (', '.join(ids), os.path.basename(f)))
            for t in dict.fromkeys(texts):
                print('   ', t.replace('\\n', ' '))
            for w in hit:
                want.remove(w)
for w in want:
    print('== %s  (no description found)' % w)
