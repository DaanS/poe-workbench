"""The shared rotations and the one way to set up a simulation.

Tree, support and gear comparisons (tree_value.py, tree_search.py, support_search.py, tests/golden.py) all measure
with ROTATIONS and make_sim, so a rotation key means the same thing everywhere. Question scripts (sim_*.py) build
their own rotation lists from the policies in sim/policies.py, but set up the simulator with make_sim too.
"""
import os, subprocess, sys
from collections import namedtuple
from .oracle import Oracle, MissingSkill
from .engine import Sim
from .witch import WitchSim
from .rules import value
from . import rules
from .buildinfo import supports_from_build, jagged_edge_shard_cap
from . import policies as P
from . import character as C

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SECONDS = 30

# label; policy factory; measure of a finished run (None: the rotation's damage in its fight length); runs on the
# necrotic variant (the build + Viper's Bite + Cobra Lash, see necrotic_variant); the class it's made for; fight length
Rotation = namedtuple('Rotation', 'label policy measure needs_necrotic cls seconds', defaults=(SECONDS,))
ROTATIONS = {
    'sa': Rotation('Shadow Assault boss: knives to 20 -> SA Ambush, spam SA, Crescendo repeat first, + Bloodstalker (30 s)',
                   lambda: P.ek20_shadow_assault(True, True), None, False, 'Shadow'),
    'viper': Rotation('Viper boss: Stealth for 20 Spectral, Blade of Night keeps Engulfed, + Bloodstalker (30 s)',
                      lambda: P.viper_spectral20(True, True), None, False, 'Shadow'),
    'bon': Rotation('Trash: Shroud -> Blade of Night Ambush that kills, repeat; damage of one Ambush to its target',
                    P.bon_oneshot, P.mean_ambush, False, 'Shadow'),
    'necro': Rotation("Necrotic boss: Viper Strike x4 -> Viper's Bite, 1 throw -> Viper Ambush, + Bloodstalker (30 s)",
                      lambda: P.vs_convert(True, 4), None, True, 'Shadow'),
    # Witch / Blood Mage: the payoff skill is the build's first damaging skill that doesn't inflict Corrupted Blood
    'bm_exsang': Rotation('Blood Mage boss: Exsanguinate only (its own Corrupted Blood is never removed) (60 s)',
                          P.exsanguinate_only, None, False, 'Witch', 60),
    'bm_payoff': Rotation('Blood Mage boss: Exsanguinate until Corrupted Blood covers a payoff hit, then the payoff (60 s)',
                          P.exsanguinate_payoff, None, False, 'Witch', 60),
    'bm_reservoir': Rotation('Blood Mage boss: as bm_payoff, + Blood Reservoir when full or before the fight ends (60 s)',
                             lambda: P.with_reservoir(P.exsanguinate_payoff()), None, False, 'Witch', 60),
    'bm_bonestorm': Rotation('Blood Mage boss: Bonestorm released at 20 spikes + Blood Reservoir when full or before '
                             'the fight ends (60 s)',
                             lambda: P.with_reservoir(P.skill_only('Bonestorm')), None, False, 'Witch', 60),
}


def oracle(build, character, args=None, **kw):
    """A PoB oracle for `build` (the character's own build, or a variant of it) with the character's campaign
    progress as base args (or `args`). The character is named explicitly: a variant's file name isn't it."""
    o = Oracle(build, list(C.oracle_args(character) if args is None else args), **kw)
    o.character = character
    return o


_BUILD_INFO = {}


def _build_info(build):
    """(supports, Jagged Edge shard cap) of a build file, parsed once per file version."""
    st = os.stat(build)
    k = (os.path.abspath(build), st.st_mtime_ns, st.st_size)
    if k not in _BUILD_INFO:
        _BUILD_INFO[k] = (supports_from_build(build), jagged_edge_shard_cap(build))
    return _BUILD_INFO[k]


def make_sim(o, build, **overrides):
    """A simulator for `build`, by its class. Shadow (engine.Sim) with the shared defaults: the build's supports and
    Jagged Edge shard cap, the Viper Strike poison limit, 7 knives hitting, single target (no kills), the boss
    Immobilised once after the first Ambush at 10 s or later. Witch (witch.WitchSim): single target, no Corrupted
    Blood cap unless enemy_life is given. Question scripts override what they vary (knives_hitting, kill_interval,
    immobilise_after=None for trash, extra_lines, enemy_life, ...)."""
    character = getattr(o, 'character', None)
    rules.use_character(character, C.profile(character)['rules'] if character else {})
    cls, _ = C.class_info(build)
    if cls == 'Witch':
        return WitchSim(o, **overrides)
    supports, shard_cap = _build_info(build)
    kw = dict(supports=supports, kill_interval=None, knives_hitting=7,
              shard_cap=shard_cap, poison_limits={'Viper Strike': value('viper_poison_limit')},
              immobilise_after=10.0)
    kw.update(overrides)
    return Sim(o, **kw)


def run(key, o, build, extra_lines=(), seconds=None, **overrides):
    """Run rotation `key` on `build` (the oracle must be for that build) for its fight length (or `seconds`) and
    return the finished simulator."""
    cls, _ = C.class_info(build)
    if cls != ROTATIONS[key].cls:
        raise C.CharacterError('rotation %r is made for a %s; %s is a %s build' % (key, ROTATIONS[key].cls, build, cls))
    sm = make_sim(o, build, extra_lines=list(extra_lines), **overrides)
    sm.run(ROTATIONS[key].policy(), seconds or ROTATIONS[key].seconds)
    return sm


def measure(key, sm, seconds=None):
    f = ROTATIONS[key].measure
    return f(sm) if f else sm.damage_by(seconds or ROTATIONS[key].seconds)


def viper_level(build):
    import re
    m = re.search(r'level="(\d+)" nameSpec="Viper Strike"', open(build).read())
    return int(m.group(1)) if m else 1


def ensure_variant(build, out, level):
    """Write `out`: `build` + Viper's Bite and Cobra Lash at `level` (skipped if the build has them)."""
    sups = 'Magnified Area I,Brutality II'
    subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'variant_build.py'), build, out,
                    '--add-skill', "Viper's Bite:%d:%s" % (level, sups), '--add-skill', 'Cobra Lash:%d:%s' % (level, sups),
                    '--after', 'Viper Strike'],
                   check=True, stdout=subprocess.DEVNULL)


def necrotic_variant(build):
    """builds/variants/<name>-necrotic.xml for `build`, (re)written when missing or older than the build."""
    name = os.path.splitext(os.path.basename(build))[0]
    out = os.path.join(ROOT, 'builds', 'variants', name + '-necrotic.xml')
    if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(build):
        os.makedirs(os.path.dirname(out), exist_ok=True)
        ensure_variant(build, out, viper_level(build))
    return out


def build_for(keys, build):
    """The build file to run rotations `keys` on: the necrotic variant (which also runs every other rotation) when
    one of them needs Viper's Bite and `build` doesn't have it, else `build`."""
    if any(ROTATIONS[k].needs_necrotic for k in keys) and 'nameSpec="Viper&apos;s Bite"' not in open(build).read() \
            and 'nameSpec="Viper\'s Bite"' not in open(build).read():
        out = necrotic_variant(build)
        print("note: rotation needs Viper's Bite; running on %s" % os.path.relpath(out, ROOT))
        return out
    return build


def check_skills(keys, character, build):
    """Before a long search: run each rotation once (cached answers) and stop with a clear message if it needs a
    skill the build doesn't have."""
    o = oracle(build, character)
    try:
        for k in keys:
            try:
                run(k, o, build)
            except MissingSkill as e:
                raise C.CharacterError('rotation %r needs %s, which %s does not have (removed from the build?)'
                                       % (k, e.skill, os.path.relpath(build, ROOT)))
    finally:
        o.close()
