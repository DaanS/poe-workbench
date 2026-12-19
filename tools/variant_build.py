"""Write a copy of a PoB build with extra skill gems (to ask PoB about skills you don't use yet).

Usage: python3 -I tools/variant_build.py <build.xml> <out.xml> --add-skill "Gem:level[:Support,Support]" [...]
       [--after "Skill"]   (new groups go after that skill's group; default: after the first group)
  e.g. --add-skill "Viper's Bite:7:Magnified Area I,Brutality II"
Skills the build already has are skipped (PoB uses the player's own gem). Each added group copies the weapon-set flags of the Viper Strike group (main daggers). Gem ids come from PoB's Gems.lua.
"""
import os, re, sys, argparse
from xml.sax.saxutils import quoteattr, unescape
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GEMS = os.path.join(ROOT, 'vendor', 'pob', 'src', 'Data', 'Gems.lua')


def gem_ids(name):
    txt = open(GEMS).read()
    m = re.search(r'\["([^"]+)"\] = \{\s*name = "%s",.*?variantId = "([^"]+)",\s*grantedEffectId = "([^"]+)"' % re.escape(name),
                  txt, re.S)
    if not m:
        raise SystemExit('gem not found in Gems.lua: %s' % name)
    return m.group(1), m.group(2), m.group(3)


def gem_xml(name, level):
    game_id, variant, effect = gem_ids(name)
    return ('<Gem corruptLevel="nil" corrupted="nil" count="1" enableGlobal1="true" enableGlobal2="true" enabled="true" '
            'gemId=%s level="%d" nameSpec=%s quality="0" skillId=%s variantId=%s/>' % (
                quoteattr(game_id), level, quoteattr(name), quoteattr(effect), quoteattr(variant)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('build')
    ap.add_argument('out')
    ap.add_argument('--add-skill', action='append', default=[])
    ap.add_argument('--after', default=None, help='insert after this skill\'s group (default: the first skill group)')
    a = ap.parse_args()
    xml = open(a.build).read()
    if a.after:
        specs = ['nameSpec=%s' % quoteattr(a.after), 'nameSpec="%s"' % a.after.replace("'", '&apos;')]
        found = [xml.find(x) for x in specs if x in xml]
        if not found:
            sys.exit('%s: no skill %r to insert after' % (a.build, a.after))
        i = found[0]
    else:
        i = xml.index('<Skill ')
    s = xml.rfind('<Skill ', 0, i + 1)
    e = xml.index('</Skill>', i) + len('</Skill>')
    head = re.match(r'<Skill [^>]*>', xml[s:e]).group(0).replace('mainActiveSkill="1"', 'mainActiveSkill="1"')
    groups, added = [], []
    have = {unescape(n, {'&apos;': "'", '&quot;': '"'}) for n in re.findall(r'nameSpec="([^"]*)"', xml)}
    for spec in a.add_skill:
        parts = spec.split(':')
        name, level = parts[0], int(parts[1])
        if name in have:            # the build has it already: PoB answers for the player's own gem and supports
            print('skipped %s: already in the build' % name)
            continue
        sups = [x for x in (parts[2].split(',') if len(parts) > 2 else []) if x]
        added.append(name)
        gems = [gem_xml(name, level)] + [gem_xml(su, 1) for su in sups]
        groups.append(head + '\n\t\t\t\t' + '\n\t\t\t\t'.join(gems) + '\n\t\t\t</Skill>')
    open(a.out, 'w').write(xml[:e] + ''.join('\n\t\t\t' + g for g in groups) + xml[e:])
    print('wrote %s (+%s)' % (a.out, ', '.join(added) or 'nothing'))


if __name__ == '__main__':
    main()
