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
  - builds/progress/<name>.args            generated PoB config: quest rewards + enemy level (do not edit)
  - builds/progress/<name>.json            what was derived and why
  - builds/profiles/<name>.json            created with defaults on the first run (tools/sim/character.py)

Quest rule: a reward counts as taken once the character has entered the area it comes from.
GGG's character API does not include 1.0 campaign stat rewards (checked 2026-12-14: quest_stats only holds
"Broken Boss Faces"), so PoB's import unticks them all; this file overrides that.

Usage: python3 -I tools/sync_progress.py <CharacterName> [--since YYYY/MM/DD (default: the profile's league_start)]
"""
import argparse, hashlib, json, os, re, shutil, sys, glob
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim import character as C

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POB_SRC = os.path.join(ROOT, 'vendor', 'pob', 'src')
POB_BUILDS = '/mnt/c/Users/daans/Documents/Path of Building (PoE2)/Builds'
CLIENT_TXT = '/mnt/c/Games/Steam/steamapps/common/Path of Exile 2/logs/Client.txt'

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


MAX_LEVEL_GAP = 10   # an area more than this many levels above a character's level isn't theirs


def attribute(events, areas):
    """Assign each non-town area entry to a character. The log has no "playing as" line, only level-ups and deaths
    with a name, so within a game session (client PID):
      - candidates: the characters named on either side of the entry (one if it's the same on both sides); before
        the first or after the last named line, every character named in the session; in a session without named
        lines, every character seen so far;
      - characters more than MAX_LEVEL_GAP levels below the area level are dropped (unless none is left);
      - one candidate left: "sure"; else the one whose level is closest to the area level: "guess".
    Returns visits {char: [(time, area_id, area_level, how)]}, level, class, unassigned entries."""
    level, klass = {}, {}
    sessions = {}
    for i, (t, pid, kind, d) in enumerate(events):
        sessions.setdefault(pid, []).append(i)
    named = {}             # event index -> char, for level / slain lines
    for i, (t, pid, kind, d) in enumerate(events):
        if kind in ('level', 'slain'):
            named[i] = d[0]
    levels = {}            # char -> [(event index, level)] from level-up lines
    for i, (t, pid, kind, d) in enumerate(events):
        if kind == 'level':
            levels.setdefault(d[0], []).append((i, d[2]))

    def level_at(c, i):
        """The character's level at event i: the last level-up before it, else one below the next one, else 1."""
        before = [lv for j, lv in levels.get(c, ()) if j < i]
        if before:
            return before[-1]
        after = [lv for j, lv in levels.get(c, ()) if j > i]
        return after[0] - 1 if after else 1

    prev_named, next_named = {}, {}
    for idx in sessions.values():
        last = None
        for i in idx:
            prev_named[i] = last
            last = named.get(i, last)
        last = None
        for i in reversed(idx):
            next_named[i] = last
            last = named.get(i, last)
    visits, unassigned = {}, []
    for i, (t, pid, kind, d) in enumerate(events):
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
            p, n = prev_named[i], next_named[i]
            in_session = {named[j] for j in sessions[pid] if j in named}
            if p and n:
                cands = sorted({p, n})          # same character on both sides, or the switch happened in between
            elif in_session:
                cands = sorted(in_session)      # before the first / after the last named line: anyone in the session
            else:
                cands = sorted(c for c in levels if levels[c][0][0] < i) or sorted(level)   # no named line here: anyone seen so far
            # a character doesn't enter areas far above its level (campaign areas unlock in order)
            ok = [c for c in cands if alvl <= level_at(c, i) + MAX_LEVEL_GAP]
            cands = ok or cands
            how = 'sure' if len(cands) == 1 else 'guess'
            if not cands:
                unassigned.append((t, aid, alvl))
                continue
            best = min(cands, key=lambda c: (abs(level_at(c, i) - alvl), c))
            visits.setdefault(best, []).append((t, aid, alvl, how))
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
    ap.add_argument('--since', default=None)
    ap.add_argument('--from-pob-save', action='store_true', help='copy the newest Windows PoB save to builds/<Name>.xml')
    args = ap.parse_args()
    name = args.character
    C.ensure_profile(name)
    since = args.since or C.profile(name)['league_start']

    areas = load_world_areas()
    quests = load_quest_rewards()
    events = list(read_log(since))
    visits, level, klass, unassigned = attribute(events, areas)
    mine = visits.get(name, [])
    norm = lambda n: re.sub(r'^the ', '', (n or '').strip().lower())  # game: "The Spires of Deshar", PoB: "Spires of Deshar"
    visited_names = {norm(areas.get(aid, {}).get('name', aid)) for _, aid, _, _ in mine}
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
    # guesses that matter: a reward area reached only by guessed entries, or a guessed last area (enemy level)
    sure_names = {norm(areas.get(aid, {}).get('name', aid)) for _, aid, _, how in mine if how == 'sure'}
    guessed_rewards = [q['area'] for v, taken, q in rewards if taken and norm(q['area']) not in sure_names]
    guessed_last = bool(last and last[3] == 'guess')
    save = newest_pob_save(name)
    out = {
        'character': name, 'class': klass.get(name), 'level_from_log': level.get(name),
        'pob_save': save, 'pob_save_mtime': datetime.fromtimestamp(os.path.getmtime(save)).isoformat() if save else None,
        'last_area': {'time': last[0], 'id': last[1], 'name': areas.get(last[1], {}).get('name'), 'level': last[2]} if last else None,
        'rewards': [{'config': v, 'taken': taken, 'stat': q['stat']} for v, taken, q in rewards],
        'choice_rewards_reached_unknown_choice': unknown_choices,
        'areas_visited': sorted(visited_names),
        'unassigned_area_entries': len(unassigned),
        'guessed_area_entries': sum(1 for x in mine if x[3] == 'guess'),
        'rewards_from_guessed_entries_only': guessed_rewards,
        'last_area_guessed': guessed_last,
        'other_characters_in_log': sorted(c for c in visits if c != name),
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

    with open(os.path.join(ROOT, C.progress_args_file(name)), 'w') as fh:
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
    if guessed_rewards or guessed_last:
        print('CHECK          the game log names no character for some area entries (several characters played in one '
              'session); attributed by level:')
        for area in guessed_rewards:
            print('                 reward area %s: only guessed entries' % area)
        if guessed_last:
            print('                 last area (enemy level %d): guessed' % last[2])


if __name__ == '__main__':
    main()
