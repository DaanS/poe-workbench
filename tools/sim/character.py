"""Characters: which ones exist, where their files are, and what differs per character.

A character is known once it has a profile, builds/profiles/<Name>.json (refresh.sh creates it on the first import).
Per-character files:
  builds/<Name>.xml               the build (refresh.sh)
  builds/progress/<Name>.args     PoB config from the game log: enemy level + quest rewards (sync_progress.py)
  builds/progress/<Name>.json     how that was derived
  builds/profiles/<Name>.json     what the build file doesn't say (see DEFAULT_PROFILE); edit by hand
  builds/raw/<Name>-*             import log and raw API answers
  builds/variants/<Name>-*.xml, builds/results/<Name>/...

Every tool takes the character name. Without one, `resolve` picks the only known character, and refuses when there
are several, so nothing runs on the wrong character by accident.
"""
import json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROFILES = os.path.join(ROOT, 'builds', 'profiles')

TREE = os.path.join(ROOT, 'vendor', 'pob', 'src', 'TreeData', '1_0', 'tree.lua')
ATTRS = (('base_str', 'Strength'), ('base_dex', 'Dexterity'), ('base_int', 'Intelligence'))


def class_attributes():
    """{class: [attributes it starts highest in]} from PoB's tree data (hybrid classes have two)."""
    s = open(TREE, errors='replace').read()
    block = s[s.index('\tclasses={'):]
    out = {}
    for m in re.finditer(r'\["base_dex"\]=(\d+),\s*\["base_int"\]=(\d+),\s*\["base_str"\]=(\d+),\s*\[?[^\n]*\n\s*name="([^"]+)"', block):
        dex, int_, str_, name = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
        vals = {'Strength': str_, 'Dexterity': dex, 'Intelligence': int_}
        top = max(vals.values())
        out.setdefault(name, [a for _, a in ATTRS if vals[a] == top])
    return out


DEFAULT_PROFILE = {
    # first day of the character's league (the game log is read from here)
    'league_start': '2026/12/11',
    # "+5 to any Attribute" nodes are valued as this attribute (null: the class's highest starting attribute)
    'attribute': None,
    # playstyle rules (scope "playstyle" in tools/sim/rules.py) measured or estimated for this character;
    # rules not listed use rules.py's default
    'rules': {},
    # Windows PoB folder (under Builds/) that result builds are copied into
    'pob_folder': None,
}


class CharacterError(SystemExit):
    pass


def known():
    """Names of all characters with a profile."""
    if not os.path.isdir(PROFILES):
        return []
    return sorted(f[:-5] for f in os.listdir(PROFILES) if f.endswith('.json'))


def resolve(name=None):
    """The character to work on: `name` (must be known), or the only known character."""
    chars = known()
    if name:
        if name not in chars:
            raise CharacterError('unknown character %r (known: %s). A new character: bash tools/refresh.sh %s'
                                 % (name, ', '.join(chars) or 'none', name))
        return name
    if len(chars) == 1:
        return chars[0]
    if not chars:
        raise CharacterError('no characters yet: bash tools/refresh.sh <CharacterName>')
    raise CharacterError('several characters (%s): name one' % ', '.join(chars))


def build_path(name):
    return os.path.join(ROOT, 'builds', name + '.xml')


def progress_args_file(name):
    """Repo-relative path of the character's generated PoB config (enemy level, quest rewards)."""
    return os.path.join('builds', 'progress', name + '.args')


def oracle_args(name):
    """PoB base args for the character: its campaign progress, enemy not a boss."""
    f = progress_args_file(name)
    if not os.path.exists(os.path.join(ROOT, f)):
        raise CharacterError('%s has no %s yet: bash tools/refresh.sh %s' % (name, f, name))
    return ['@' + f, 'enemyIsBoss=None']


def profile(name):
    """The character's profile with defaults filled in."""
    p = dict(DEFAULT_PROFILE)
    path = os.path.join(PROFILES, name + '.json')
    if os.path.exists(path):
        with open(path) as f:
            p.update(json.load(f))
    return p


def ensure_profile(name, **values):
    """Create builds/profiles/<Name>.json with the defaults (plus `values`) if it doesn't exist. Returns its path."""
    path = os.path.join(PROFILES, name + '.json')
    if not os.path.exists(path):
        os.makedirs(PROFILES, exist_ok=True)
        p = dict(DEFAULT_PROFILE, **values)
        with open(path, 'w') as f:
            json.dump(p, f, indent=2)
            f.write('\n')
        print('created %s (edit it for league start, attribute choice, playstyle rules)' % os.path.relpath(path, ROOT))
    return path


def class_info(build):
    """(class, ascendancy) as PoB recorded them in the build file."""
    head = open(build, errors='replace').read(4000)
    m = re.search(r'<Build [^>]*>', head)
    tag = m.group(0) if m else ''
    c = re.search(r'\bclassName="([^"]*)"', tag)
    a = re.search(r'\bascendClassName="([^"]*)"', tag)
    return (c.group(1) if c else None), (a.group(1) if a and a.group(1) != 'None' else None)


def attribute_choice(name, build):
    """The attribute "+5 to any Attribute" nodes are valued as, for this character."""
    p = profile(name) if name else DEFAULT_PROFILE
    if p.get('attribute'):
        return p['attribute']
    cls, _ = class_info(build)
    opts = class_attributes().get(cls) or ['Dexterity']
    if len(opts) > 1:
        print('note: %s starts with equal %s; valuing "+5 to any Attribute" as %s (set "attribute" in the profile)'
              % (cls, ' and '.join(opts), opts[0]), file=sys.stderr)
    return opts[0]


def require_class(name, cls, what):
    """Stop with a clear message when `what` (a script or rotation made for `cls`) is used on another class."""
    have, _ = class_info(build_path(name))
    if have != cls:
        raise CharacterError('%s is made for a %s; %s is a %s' % (what, cls, name, have))
