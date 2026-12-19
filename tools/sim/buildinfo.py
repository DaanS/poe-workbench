"""Facts read straight from the PoB build file and PoB's game data (no guessing)."""
import os, re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def skill_groups(xml_path):
    """[(active skill name, [support names], {gem name: level})] from the build's skill groups."""
    s = open(xml_path, errors='replace').read()
    out = []
    for grp in re.findall(r'<Skill [^>]*>(.*?)</Skill>', s, re.S):
        gems = re.findall(r'<Gem [^>]*nameSpec="([^"]*)"[^>]*>', grp)
        levels = {m.group(2): int(m.group(1)) for m in re.finditer(r'<Gem [^>]*level="(\d+)"[^>]*nameSpec="([^"]*)"', grp)}
        for m in re.finditer(r'<Gem [^>]*nameSpec="([^"]*)"[^>]*level="(\d+)"', grp):
            levels[m.group(1)] = int(m.group(2))
        if gems:
            out.append((gems[0], gems[1:], levels))
    return out


def supports_from_build(xml_path):
    return {name: sup for name, sup, _ in skill_groups(xml_path)}


def gem_level(xml_path, name):
    for active, _, levels in skill_groups(xml_path):
        if name in levels:
            return levels[name]
    return None


def jagged_edge_shard_cap(xml_path):
    """Jagged Edge 'Maximum {0} shards' at the gem's level (skill_buff_grants_maximum_jagged_edges_+)."""
    lvl = gem_level(xml_path, 'Jagged Edge')
    if not lvl:
        return 0
    s = open(os.path.join(ROOT, 'vendor', 'pob', 'src', 'Data', 'Skills', 'act_int.lua'), errors='replace').read()
    i = s.find('skills["JaggedEdgePlayer"]')
    blk = s[i:s.find('\nskills["', i + 5)]
    m = re.search(r'\n\t\t\t\t\[%d\] = \{ (\d+),' % lvl, blk)
    return int(m.group(1)) if m else 0
