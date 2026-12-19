"""Sync a character's current state from local files, no typing needed.

Build data comes from `bash tools/pob_headless.sh --import <Name>` (GGG's API via PoB's own import code),
which writes builds/<Name>.xml. With --from-pob-save this tool copies the newest Windows PoB save instead.

Reads (on demand only, never watches files):
  - (--from-pob-save only) the newest Windows PoB save for the character (matched by lastCharacterHash),
  - the game's Client.txt, ONLY the "Generating level N area" and "<name> (<class>) is now level N" /
    "<name> has been slain." system lines (chat and everything else is ignored),
  - PoB's QuestRewards.lua / WorldAreas.lua (vendor/pob) to map areas to campaign rewards.

Writes:
  - builds/<name>.xml                      (--from-pob-save only) copy of the newest PoB save
  - builds/scenarios/_progress.args        generated PoB config: quest rewards + enemy level (do not edit)
  - builds/progress/<name>.json            what was derived and why

Quest rule: a reward counts as taken once the character has entered the area it comes from.
GGG's character API does not include 1.0 campaign stat rewards (checked 2026-12-14: quest_stats only holds
"Broken Boss Faces"), so PoB's import unticks them all; this file overrides that.

Usage: python3 -I tools/sync_progress.py <CharacterName> [--since YYYY/MM/DD]
"""
import argparse, hashlib, json, os, re, shutil, sys, glob
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POB_SRC = os.path.join(ROOT, 'vendor', 'pob', 'src')
POB_BUILDS = '/mnt/c/Users/daans/Documents/Path of Building (PoE2)/Builds'
CLIENT_TXT = '/mnt/c/Games/Steam/steamapps/common/Path of Exile 2/logs/Client.txt'
LEAGUE_START = '2026/12/11'  # Conquerors of Wraeclast

RE_LINE = re.compile(r'^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) \d+ [0-9a-f]+ \[(?:INFO|DEBUG) Client (\d+)\] (.*)$')
RE_AREA = re.compile(r'^Generating level (\d+) area "([^"]+)"')
RE_LEVEL = re.compile(r'^: (\w+) \(([\w ]+)\) is now level (\d+)$')
RE_SLAIN = re.compile(r'^: (\w+) has been slain\.$')


def load_world_areas():
    s = open(os.path.join(POB_SRC, 'Data', 'WorldAreas.lua'), errors='replace').read()
    areas = {}
    for aid, body in re.findall(r'\nworldAreas\["([^"]+)"\] = \{(.*?)\n\}', s, re.S):
        base = re.search(r'\n\tbaseName = "([^"]*)"', body)
        areas[aid] = {
            'name': base.group(1) if base else aid,
            'town': 'isTown = true' in body or aid.endswith('_town'),
            'hideout': 'isHideout = true' in body,
        }
    return areas


def load_quest_rewards():
    s = open(os.path.join(POB_SRC, 'Data', 'QuestRewards.lua'), errors='replace').read()
    quests = []
    for blk in re.findall(r'\n\t\{(.*?)\n\t\}', s, re.S):
        def g(k):
            m = re.search(r'\["%s"\] = "([^"]*)"' % k, blk)
            return m.group(1) if m else None
        quests.append({
            'description': g('Description'), 'area': g('Area'), 'info': g('Info'), 'stat': g('Stat'),
            'useConfig': '["useConfig"] = true' in blk, 'options': '["Options"]' in blk,
        })
    return quests


def read_log(since):
    """Yield (time, pid, kind, data) for the few system lines we use."""
    with open(CLIENT_TXT, 'rb') as fh:
        for raw in fh:
            if raw[:10].decode('ascii', 'replace') < since:
                continue
            line = raw.decode('utf-8', 'replace').rstrip('\r\n')
            m = RE_LINE.match(line)
            if not m:
                continue
            t, pid, rest = m.groups()
            if rest.startswith('Generating level'):
                a = RE_AREA.match(rest)
                if a:
                    yield t, pid, 'area', (int(a.group(1)), a.group(2))
            elif rest.startswith(': '):
                lv = RE_LEVEL.match(rest)
                if lv:
                    yield t, pid, 'level', (lv.group(1), lv.group(2), int(lv.group(3)))
                    continue
                sl = RE_SLAIN.match(rest)
                if sl:
                    yield t, pid, 'slain', (sl.group(1),)


def attribute(events, areas):
    """Assign each non-town area entry to a character: among characters seen in the same game session
    (client PID), the one whose level at that moment is closest to the area level."""
    level = {}             # char -> current level
    klass = {}
    session_chars = {}     # pid -> set of chars with events in that session
    for t, pid, kind, d in events:
        if kind in ('level', 'slain'):
            session_chars.setdefault(pid, set()).add(d[0])
    visits = {}            # char -> list of (time, area_id, area_level)
    unassigned = []
    for t, pid, kind, d in events:
        if kind == 'level':
            level[d[0]] = d[2]
            klass[d[0]] = d[1]
        elif kind == 'slain':
            level.setdefault(d[0], 1)
        elif kind == 'area':
            alvl, aid = d
            info = areas.get(aid, {})
            if info.get('town') or info.get('hideout'):
                continue
            cands = session_chars.get(pid, set())
            if not cands:
                unassigned.append((t, aid, alvl))
                continue
            best = min(cands, key=lambda c: abs(level.get(c, 1) - alvl))
            visits.setdefault(best, []).append((t, aid, alvl))
    return visits, level, klass, unassigned


def newest_pob_save(name):
    want = hashlib.sha1(name.encode()).hexdigest()
    best = None
    for path in glob.glob(os.path.join(POB_BUILDS, '**', '*.xml'), recursive=True):
        try:
            head = open(path, errors='replace').read()
        except OSError:
            continue
        if 'lastCharacterHash="%s"' % want in head:
            if not best or os.path.getmtime(path) > os.path.getmtime(best):
                best = path
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character')
    ap.add_argument('--since', default=LEAGUE_START)
    ap.add_argument('--from-pob-save', action='store_true', help='copy the newest Windows PoB save to builds/<Name>.xml')
    args = ap.parse_args()
    name = args.character

    areas = load_world_areas()
    quests = load_quest_rewards()
    events = list(read_log(args.since))
    visits, level, klass, unassigned = attribute(events, areas)
    mine = visits.get(name, [])
    norm = lambda n: re.sub(r'^the ', '', (n or '').strip().lower())  # game: "The Spires of Deshar", PoB: "Spires of Deshar"
    visited_names = {norm(areas.get(aid, {}).get('name', aid)) for _, aid, _ in mine}
    current = norm(areas.get(mine[-1][1], {}).get('name')) if mine else None

    rewards, unknown_choices = [], []
    for q in quests:
        if not q['useConfig']:
            continue
        var = 'quest%s%s%s' % (q['description'], q['area'], q['info'])
        if q['options']:
            if norm(q['area']) in visited_names:
                unknown_choices.append(var)  # choice reward: area reached, choice unknown -> leave PoB default
            continue
        rewards.append((var, norm(q['area']) in visited_names, q))

    last = mine[-1] if mine else None
    save = newest_pob_save(name)
    out = {
        'character': name, 'class': klass.get(name), 'level_from_log': level.get(name),
        'pob_save': save, 'pob_save_mtime': datetime.fromtimestamp(os.path.getmtime(save)).isoformat() if save else None,
        'last_area': {'time': last[0], 'id': last[1], 'name': areas.get(last[1], {}).get('name'), 'level': last[2]} if last else None,
        'rewards': [{'config': v, 'taken': taken, 'stat': q['stat']} for v, taken, q in rewards],
        'choice_rewards_reached_unknown_choice': unknown_choices,
        'areas_visited': sorted(visited_names),
        'unassigned_area_entries': len(unassigned),
    }

    os.makedirs(os.path.join(ROOT, 'builds', 'progress'), exist_ok=True)
    os.makedirs(os.path.join(ROOT, 'builds', 'scenarios'), exist_ok=True)
    json.dump(out, open(os.path.join(ROOT, 'builds', 'progress', name + '.json'), 'w'), indent=2)

    build_level = None
    dst = os.path.join(ROOT, 'builds', name + '.xml')
    if save and args.from_pob_save:
        shutil.copyfile(save, dst)
    if os.path.exists(dst):
        m = re.search(r'<Build [^>]*\blevel="(\d+)"', open(dst, errors='replace').read())
        build_level = int(m.group(1)) if m else None

    with open(os.path.join(ROOT, 'builds', 'scenarios', '_progress.args'), 'w') as fh:
        fh.write('# GENERATED by tools/sync_progress.py for %s — do not edit\n' % name)
        if last:
            fh.write('# last area: %s (%s), level %d at %s\n' % (out['last_area']['name'], last[1], last[2], last[0]))
            fh.write('enemyLevel=%d\n' % last[2])
        for v, taken, q in rewards:
            fh.write('%s=%s\n' % (v, 'true' if taken else 'false'))

    # Report
    print('character      %s (%s), level %s per log' % (name, out['class'], out['level_from_log']))
    print('build file     builds/%s.xml, level %s%s' % (name, build_level,
          ('  <-- OUT OF DATE: run  bash tools/pob_headless.sh --import %s' % name)
          if build_level and out['level_from_log'] and build_level < out['level_from_log'] else ''))
    if last:
        print('last area      %s (%s), level %d' % (out['last_area']['name'], last[1], last[2]))
    print('quest rewards  (area entered => taken)')
    for v, taken, q in rewards:
        if taken:
            here = '   <-- you are in this area now: counted as taken' if norm(q['area']) == current else ''
            print('   + %-28s %s%s' % (q['area'] + ': ' + q['info'], q['stat'], here))
    if unknown_choices:
        print('   ? choice rewards reached, choice unknown (PoB default kept): %s' % ', '.join(unknown_choices))
    if unassigned:
        print('note           %d area entries could not be attributed to a character' % len(unassigned))


if __name__ == '__main__':
    main()
