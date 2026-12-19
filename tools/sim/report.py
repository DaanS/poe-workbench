"""Shared report lines for the question scripts."""
from .rules import RULES, assumed, value, from_profiles


def footer(sim, extra_assumptions=()):
    """What the numbers include from the build (Darkness), then every assumed rule they depend on."""
    print('\n' + sim.darkness_summary())
    print(sim.rage_summary())
    if sim.t > 0 and value('crit_recently_tracked'):
        print('Chance of no Critical Hit in the past 4 s, averaged over the fight: %.0f%%' % (100 * sim.crit_q_seconds / sim.t))
    for ln in sim.build_lines_used:
        print('  read from build: ' + ln)
    if sim.chance_triggers:
        print('Chance-based effects (counted at expected value): ' + ', '.join(
            '%s ~%.1f triggers' % kv for kv in sim.chance_triggers.items()))
    print('Eye for Trouble etc.: enemies are High Alert for %.0f s after you enter Stealth (PoB applies the damage)'
          % RULES['high_alert_duration_s']['value'])
    for ln in sim.darkness_lines:
        print('  read from build: ' + ln)
    for ln in sim.darkness_ignored:
        print('  NOT modelled: ' + ln)
    for k in from_profiles():
        print('Character rule: %s = %r (%s)' % (k, RULES[k]['value'], RULES[k]['source']))
    print('Assumed rules these numbers used (not yet confirmed):')
    for k in assumed(only_read=True):
        print('  - %s: %s' % (k, RULES[k]['source']))
    for ln in extra_assumptions:
        print('  - ' + ln)


def skipped(items):
    """items: [(rotation label, missing skill)] -> one line each (rotations that need a skill the build lacks)."""
    if items:
        print('\nSkipped (a skill the build does not have):')
        for label, skill in items:
            print('  - %s: needs %s' % (label, skill))


def first_run(items, idx=-1):
    """The first finished run in a results list (items are tuples; the Sim at position idx), or exit if none."""
    for it in items:
        return it[idx]
    raise SystemExit('no rotation could run: every one needs a skill the build does not have')
