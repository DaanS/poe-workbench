"""Read the Darkness / Rage bar and Stealth from a gameplay recording (1920x1080 HUD) into a scenario file.

What it reads, 10 times per second (ffmpeg needed):
  - the thin bar above the mouse-button skills: Darkness is teal and fills from the right, Rage is red and fills from the
    left (player-confirmed 2026-12-18); 46 five-pixel cells = the full bar = your maximum Darkness (--max-darkness, 30)
  - Stealth: the right-mouse skill icon (Ethereal Knives) turns purple; read as its mean green value dropping
  - which skill gave the Stealth: the bottom skill row (Q E R T F); a slot that darkens right as Stealth starts was used
    (cooldown overlay). --shroud-slot / --bloodstalker-slot (default R / F, the player's key binds 2026-12-18).
    Cross-check: Shroud entries gain ~11 Darkness (Conceal), Bloodstalker entries none.
Ambushes: a Stealth period that ends with Darkness dropping (or ends with almost none, i.e. an Ambush with ~0 Darkness).
Stealth that ends without Darkness dropping (Stealth broken without an Ambush, or a misread) is listed but not counted.

Only the Shadow's HUD (Darkness / Rage bar, Stealth icon) is known; other classes are refused.

Usage: python3 -I tools/clip_hud.py <video> <out.json> [--character Name] [--start S] [--end S]
Output JSON: {"character", "source", "start", "end", "frames": [[t, darkness, rage, stealth], ...],
              "ambushes": [{"t", "before", "after", "stealth_from"}, ...], "skipped": [...]}
"""
import os, sys, json, argparse, subprocess, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim import character as C

W, H = 250, 70                 # crop at x 1440, y 930 (1920x1080)
CROP = 'crop=%d:%d:1440:930' % (W, H)
SW, SH = 260, 50               # bottom skill row: crop at x 1430, y 1015
SCROP = 'crop=%d:%d:1430:1015' % (SW, SH)
SLOTS = {'Q': 6, 'E': 57, 'R': 108, 'T': 159, 'F': 210}   # slot x start in that crop (40 px wide)
C0, C1 = 2, 47                 # bar cells (5 px) holding the 30-point bar
FPS = 10
BAR = 30                       # Darkness the full bar stands for (--max-darkness)


def frames(video, start, end, crop=CROP, w=W, h=H):
    cmd = ['ffmpeg', '-v', 'error', '-ss', str(start), '-t', str(end - start), '-i', video,
           '-vf', 'fps=%d,format=rgb24,%s' % (FPS, crop), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    fs = w * h * 3
    return [raw[i:i + fs] for i in range(0, len(raw) - fs + 1, fs)]


def slot_brightness(f, key):
    x0 = SLOTS[key]
    s = k = 0
    for x in range(x0, x0 + 40, 2):
        for y in range(6, 46, 2):
            i = (y * SW + x) * 3
            s += f[i] + f[i + 1] + f[i + 2]
            k += 1
    return s / k / 3


def _px(f, x, y):
    i = (y * W + x) * 3
    return f[i], f[i + 1], f[i + 2]


def cells(f):
    out = ''
    for c in range(0, W, 5):
        v = [_px(f, x, y) for x in range(c, c + 5) for y in (4, 5, 6)]
        t = sum(1 for r, g, b in v if g - r > 14 and b - r > 6)
        rr = sum(1 for r, g, b in v if r - g > 40 and r > 100)
        out += 'R' if rr >= 5 else ('T' if t >= 5 else '.')
    return out


def read(f):
    s = cells(f)
    left, miss = None, 0
    for c in range(C1, C0 - 1, -1):          # Darkness: teal from the right end, single-cell gaps allowed
        if s[c] == 'T':
            left, miss = c, 0
        else:
            miss += 1
            if miss >= 2 and (left is not None or c < C1 - 2):
                break
    dk = 0.0 if left is None else (C1 + 1 - left) / (C1 - C0 + 1) * BAR
    right, miss = None, 0
    for c in range(C0, C1 + 1):              # Rage: red from the left end
        if s[c] == 'R':
            right, miss = c, 0
        else:
            miss += 1
            if miss >= 2:
                break
    rg = 0.0 if right is None else (right - C0 + 1) / (C1 - C0 + 1) * BAR
    g = sum(_px(f, x, y)[1] for x in range(200, 242, 3) for y in range(25, 66, 3)) / (14 * 14)
    return round(dk, 1), round(rg, 1), g < 57


def stealth_source(rows, slots, i, shroud_key, bs_key):
    """Which skill gave the Stealth that starts at frame i: the slot that darkens most (cooldown overlay)."""
    a, b = max(0, i - 3), min(len(slots) - 1, i + 5)
    drop = {k: slots[a][k] - slots[b][k] for k in (shroud_key, bs_key)}
    k = max(drop, key=drop.get)
    if drop[k] < 15:
        return None
    return 'Shroud' if k == shroud_key else 'Bloodstalker'


def ambushes(rows, slots=None, shroud_key='R', bs_key='F'):
    t = [r[0] for r in rows]
    dk = [r[1] for r in rows]
    st = [r[3] for r in rows]
    med = [statistics.median(dk[max(0, i - 1):i + 2]) for i in range(len(dk))]   # one-frame flashes out
    amb, skipped = [], []
    start = None
    for i in range(1, len(st)):
        if st[i] and not st[i - 1]:
            start = i
        if st[i - 1] and not st[i]:
            before = max(med[max(0, i - 6):i])
            after = min(dk[i:i + 5]) if dk[i:i + 5] else before
            rec = dict(t=t[i], before=round(before, 1), after=round(after, 1), max=BAR)
            if slots and start is not None:
                rec['stealth_from'] = stealth_source(rows, slots, start, shroud_key, bs_key)
            (amb if (before - after >= 3 or before < 3) else skipped).append(rec)
    return amb, skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('video')
    ap.add_argument('out')
    ap.add_argument('--character', default=None, help='who is playing (default: the only known character)')
    ap.add_argument('--start', type=float, default=0.0)
    ap.add_argument('--end', type=float, default=None)
    ap.add_argument('--max-darkness', type=float, default=30, help='your maximum Darkness: the full bar (e.g. 35 with A Debt to Darkness)')
    ap.add_argument('--shroud-slot', default='R', choices=sorted(SLOTS))
    ap.add_argument('--bloodstalker-slot', default='F', choices=sorted(SLOTS))
    a = ap.parse_args()
    a.character = C.resolve(a.character)
    cls, _ = C.class_info(C.build_path(a.character))
    if cls != 'Shadow':
        sys.exit("clip_hud.py only knows the Shadow's HUD (Darkness bar, Stealth icon); %s is a %s" % (a.character, cls))
    end = a.end
    if end is None:
        p = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', a.video],
                           check=True, capture_output=True, text=True)
        end = float(p.stdout.strip())
    global BAR
    BAR = a.max_darkness
    rows = [(round(a.start + i / FPS, 2),) + read(f) for i, f in enumerate(frames(a.video, a.start, end))]
    slots = [{k: slot_brightness(f, k) for k in SLOTS} for f in frames(a.video, a.start, end, SCROP, SW, SH)]
    amb, skipped = ambushes(rows, slots, a.shroud_slot, a.bloodstalker_slot)
    json.dump(dict(character=a.character, source=os.path.basename(a.video), start=a.start, end=end, frames=rows, ambushes=amb,
                   skipped=skipped), open(a.out, 'w'))
    dks = [x['before'] for x in amb]
    print('%d frames, %d Ambushes (%d Stealth periods without a Darkness drop skipped); Darkness at Ambush: mean %.1f, '
          '%d at the cap, %d below 3; time at the cap %.0f%%' % (
              len(rows), len(amb), len(skipped), sum(dks) / max(1, len(dks)), sum(1 for x in dks if x >= BAR - 0.5),
              sum(1 for x in dks if x < 3), 100 * sum(1 for r in rows if r[1] >= BAR - 0.5) / max(1, len(rows))))
    src = [x.get('stealth_from') for x in amb]
    print('Stealth from: Shroud %d, Bloodstalker %d, unknown %d' % (src.count('Shroud'), src.count('Bloodstalker'),
                                                                   src.count(None)))


if __name__ == '__main__':
    main()
