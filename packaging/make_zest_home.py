"""Draws what Zest does on the front page, next to the logo (needs cairosvg, like make_zest.py).

    python packaging/make_zest_home.py

Writes lol_matchup_checker/assets/home-<what>.webp and home.json (where each of them goes: x, y, width, height).
Peek, the hellos, sit and slide belong to the logo (128 x 128, x and y are from its top left corner): what's hidden behind it
is cut out, so the app only has to lay the pictures over it. Rope, hoop and swing are loops for anywhere on the page: x and y
are from the point she stands on, or the one the swing hangs from.
"""
import io
import json
import math
import sys
from multiprocessing import Pool
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_zest import CR, G1, INK, MOUTH, O, OD, S, C, bez, eyes, head, limb, line, placed, ribbon, shoe, spot  # noqa: E402

W, H, LEFT, TOP, SIZE = 560, 200, 216, 60, 128  # the stage, and the logo on it
OVER = 18  # room above it, for when she jumps
FPS, SCALE, GROUND, K = 20, 1.5, 186, 0.4  # K: how big she is
MOUTH = {**MOUTH, "smile": line("M421 207 Q436 220 451 207", INK, 4), "ooh": '<ellipse cx="436" cy="211" rx="7" ry="8.5" fill="#8c2f1c"/>'}

# ---- a pose is a set of numbers, so there's always something between two of them
STAND = dict(x=400, y=GROUND, face=-1, dy=0, rot=0, sx=1, sy=1, lf=(388, 295, 0), rf=(478, 295, 0), lq=(338, 232), lp=(350, 252),
             rq=(532, 224), rp=(520, 250), eyes="open", open=1, look=(0, 0), mouth="smile", bow=0,
             h1=(292, 150), h2=(314, 258), h3=(288, 306), turns=2.6, ph=.3, r=34, w=36)
SIT = {**STAND, "dy": 43, "lf": (364, 256, -62), "rf": (502, 256, 62), "lq": (336, 230), "lp": (342, 254), "rq": (530, 228), "rp": (524, 254),
       "h1": (292, 176), "h2": (306, 268), "h3": (268, 318)}


def mix(a, b, u):
    if isinstance(a, tuple):
        return tuple(x + (y - x) * u for x, y in zip(a, b))
    return a + (b - a) * u if isinstance(a, (int, float)) else (a if u < .5 else b)


def ease(u):
    u = max(0, min(1, u))
    return u * u * (3 - 2 * u)


def play(t, keys):
    """keys: [(when, pose or what's different from the last one)]"""
    now = None
    before = when = None
    for at, change in keys:
        pose = {**(before or {}), **change}
        if t <= at:
            if before is None:
                return dict(pose)
            u = ease((t - when) / (at - when))
            now = {k: mix(before[k], pose[k], u) for k in pose}
            return now
        before, when = pose, at
    return dict(before)


def zest(p):
    k = dict(dy=p["dy"], rot=p["rot"], sx=p["sx"], sy=p["sy"], base=305)
    root = spot(368, 140, **k)
    hair = ribbon(bez(root, *(p[h] for h in ("h1", "h2", "h3"))), turns=p["turns"], ph=p["ph"], R0=p["r"], W=p["w"], taper=.35)
    (lx, ly, lr), (rx, ry, rr) = p["lf"], p["rf"]
    legs = line(f"M404 244 Q{(404 + lx) / 2 - 2:.1f} {(250 + ly) / 2:.1f} {lx + 5:.1f} {ly - 3:.1f} "
                f"M462 244 Q{(462 + rx) / 2 + 2:.1f} {(250 + ry) / 2:.1f} {rx - 5:.1f} {ry - 3:.1f}", OD, 10) + shoe(lx, ly, lr) + shoe(rx, ry, rr)
    face = eyes(p["eyes"], p["open"], p["look"])
    body = legs + limb((504, 192), p["rq"], p["rp"]) + head(face + MOUTH[p["mouth"]], bow=p["bow"]) + limb((362, 214), p["lq"], p["lp"])
    f = p["face"] if abs(p["face"]) > .12 else math.copysign(.12, p["face"])
    return (f'<g transform="translate({p["x"]:.2f} {p["y"]:.2f}) scale({K * f:.4f} {K}) translate(-432 -305)">'
            + p.get("back", "") + hair + placed(body + p.get("held", ""), **k) + p.get("front", "") + "</g>")


def shade(x, k=1.0):
    return f'<ellipse cx="{x:.1f}" cy="{GROUND + 2}" rx="{27 * k:.1f}" ry="{3 * k:.1f}" fill="#090c10"/>' if k > .05 else ""


def peel(points, width=22.0):
    """A strip of peel along these points, like the P of the logo."""
    d = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in points)
    return line(d, OD, width + 5) + line(d, O, width) + line(d, CR, width * .3)


def hold(x, y):
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{O}" stroke="{OD}" stroke-width="1"/>'


# ---- the hello. Everything behind the logo is drawn on the left side, and mirrored for the right one.

BEHIND = {**STAND, "face": 1, "x": 276, "y": 176, "h1": (330, 150), "h2": (340, 210), "h3": (372, 250), "turns": 1.6, "r": 22, "w": 26,
          "lp": (392, 232), "lq": (380, 226), "rp": (480, 240), "rq": (500, 226), "lf": (446, 280, 0), "rf": (476, 280, 0)}
OUT = {"x": 252, "y": 96, "rot": -14, "h1": (306, 110), "h2": (296, 176), "h3": (252, 170), "turns": 2.0, "r": 26, "w": 32}


def mirrored(p):
    return {**p, "x": 2 * (LEFT + SIZE / 2) - p["x"], "face": -p["face"]}


def peek(t):
    """2.5 s: her eyes come up over the top left corner, look around, and she's gone again."""
    p = play(t, [(0, {**BEHIND, "mouth": "ooh"}), (.15, {}), (.50, {"x": 247, "y": 108, "rot": -6, "bow": 10}), (.75, {"look": (-3, -1)}), (.95, {**OUT, "bow": -6}),
                 (1.15, {"look": (-4, 0), "rot": -22, "x": 258}), (1.45, {"look": (4, 0), "rot": 2, "x": 242, "bow": 8}), (1.60, {"open": .1}), (1.70, {"open": 1}), (1.88, {}),
                 (2.10, {**BEHIND, "mouth": "ooh", "bow": -20}), (2.5, {})])
    out = ease((t - .35) / .2) * (1 - ease((t - 1.90) / .12))
    front = hold(LEFT + 4, 72) + hold(LEFT + 64, TOP + 1) if out > .5 else ""
    return zest(p), front


def words(text, x, y, size, u):
    """The speech bubble. u: how much of it is there"""
    if u <= 0:
        return ""
    wide = size * .585 * len(text) + 24
    return (f'<g transform="translate({x} {y}) scale({u:.3f}) rotate({3 - 3 * u:.1f})"><path d="M0 0 Q12 1 20 6 H{wide:.0f} a12 12 0 0 1 12 12 v4 a12 12 0 0 1 -12 12 H24 '
            f'a12 12 0 0 1 -12 -12 v-5 Q8 7 0 0z" fill="#fff3dc"/><text x="{(wide + 24) / 2:.1f}" y="{20 + size * .35:.1f}" text-anchor="middle" font-family="Poppins, Lato, DejaVu Sans" '
            f'font-weight="bold" font-size="{size}" fill="{INK}">{text}</text></g>')


def hello(text):
    """2.9 s: up she comes on the other side, waves, says hi, and jumps down to where she sits."""
    def draw(t):
        w = S((t - .55) * 2.6) if .5 < t < 1.95 else 0
        up = {"x": 241, "y": 97, "rot": -16, "eyes": "happy", "mouth": "open", "h1": (300, 90), "h2": (276, 190), "h3": (214, 150), "turns": 2.4, "r": 32, "w": 36}
        p = play(t, [(0, {**BEHIND, "mouth": "open", "bow": -10}), (.10, {}), (.32, {**up, "y": 88, "sy": 1.06, "sx": .96, "bow": 16}), (.44, {"y": 101, "sy": .95, "sx": 1.04, "bow": -8}),
                     (.56, {"y": 96, "sy": 1, "sx": 1, "bow": 0, "lq": (312, 206), "lp": (302, 150)}), (1.95, {}), (2.05, {"y": 101, "sy": .93})])
        if .5 < t < 2.0:
            p["lp"], p["bow"], p["y"] = (302 + 17 * w, 150 + 4 * abs(w)), 6 * w, p["y"] - 2.5 * abs(S((t - .55) * 1.3))
        p = mirrored(p)
        if t > 2.05:
            u = min(1, (t - 2.05) / .40)
            there = mirrored({**BEHIND, **up, "y": 101, "sy": .93, "lq": (312, 206), "lp": (302, 150)})
            fall = {**STAND, "eyes": "happy", "mouth": "open", "lp": (318, 176), "lq": (322, 210), "rp": (546, 176), "rq": (542, 210), "lf": (380, 290, 20), "rf": (486, 290, -20),
                    "h1": (300, 90), "h2": (300, 190), "h3": (250, 130)}
            for key in fall:
                p[key] = mix(there[key], fall[key], ease(u * 1.4))
            p["x"], p["y"] = mix(there["x"], 400, u), 101 - 26 * math.sin(math.pi * min(1, u * 1.25)) * (u < .8) + (GROUND - 101) * u ** 2.2
            p["face"] = -1
        if t > 2.45:
            p = play(t, [(2.45, {**STAND, "eyes": "happy", "mouth": "open", "sy": .86, "sx": 1.10, "lp": (330, 240)}), (2.60, {"sy": 1.03, "sx": .98, "mouth": "smile"}), (2.90, SIT)])
        front = hold(LEFT + SIZE - 46, TOP + 1) if .3 < t < 2.05 else ""
        v = (t - .62) / .16
        size = 0 if v < 0 or t > 2.08 else (1 + .12 * math.sin(math.pi * min(1, v)) if v > .7 else v / .7) * (1 - ease((t - 1.96) / .12))
        return (shade(p["x"], ease((t - 2.2) / .3)) if t > 2.2 else "") + zest(p), front, words(text, 374, 66, 15, size)
    return draw


# ---- sitting there

def sitting(t):
    """Frame 0 is what's shown most of the time, the others are one blink."""
    p = dict(SIT)
    p["open"] = {0: 1, 1: .55, 2: .1, 3: .1, 4: .6}[round(t * FPS)]
    return "", shade(p["x"], 1.25) + zest(p)


AT, HANGS = (280, GROUND), (280, -10)  # where the loops are drawn: her feet, the top of the swing


def swing(t):
    """1.8 s a loop: back and forth."""
    f = t / 1.8
    a, v, long = 20 * S(f), C(f), 150
    px, py = HANGS
    ropes = (f'<g transform="translate({px} {py}) rotate({-a:.2f})">' + line(f"M0 0 L-31 {long} M0 0 L31 {long}", CR, 2.2) + peel([(-34, long), (34, long)], 6) + "</g>")
    q = math.radians(-a)
    x, y, legs = px - math.sin(q) * long, py + math.cos(q) * long, 26 * v
    p = {**SIT, "x": x, "y": y, "dy": 47, "eyes": "happy", "mouth": "open", "lp": (344, 150), "lq": (330, 196), "rp": (520, 150), "rq": (536, 190),
         "lf": (400 - legs, 292 - abs(legs) * .25, legs * 1.2), "rf": (464 - legs, 292 - abs(legs) * .25, legs * 1.2), "bow": 14 * v,
         "h1": (300 + 30 * v, 150), "h2": (300 + 70 * v, 236), "h3": (262 + 120 * v, 280 - 30 * abs(v))}
    return "", ropes + f'<g transform="rotate({-a * .9:.2f} {x:.1f} {y:.1f})">{zest(p)}</g>'


def rope(t):
    """5.2 s a loop: she skips seven times with her own hair, and catches her breath."""
    T, rest = .55, 1.35
    u = (t - rest) / T
    landing = t / T if t < T / 4 else None
    phi = 2 * math.pi * (u if u > 0 else landing or 0)
    c, s = math.cos(phi), math.sin(phi)
    air = max(0, c - .05) ** .8 if u > .5 or landing is not None else 0
    low = max(0, -c - .55) / .45 if u > 0 else ease((t - 1.05) / .2) * .8 if t < rest else 0
    if u <= 0:
        phi, c, s = 0, 1, 1e-3
    breath = 0 if u > 0 else S(t * 1.6) * ease(t / .3) * (1 - ease((t - .95) / .1))
    p = {**STAND, "x": AT[0], "y": GROUND - 17 * air, "eyes": "happy" if u > 0 or t < .25 else "open", "mouth": "open", "sy": 1 + .04 * air - .07 * low + .015 * breath,
         "sx": 1 - .03 * air + .05 * low - .01 * breath, "bow": 12 * s, "lf": (388 - 6 * air, 295 - 12 * air, 22 * air), "rf": (478 + 6 * air, 295 - 12 * air, -22 * air)}
    p["open"] = max(.05, min(1, abs(t - .65) / .07))
    wy = 236 + 9 * s
    p.update(lq=(330, 226), lp=(318, wy), rq=(536, 226), rp=(546, wy), h1=(296, 116 - 14 * air), h2=(276, 196 + 14 * s), h3=(318, wy), turns=1.8)
    far = 72 + (GROUND - p["y"]) / K if c > 0 else 218
    pts = []
    for i in range(41):
        v = i / 40
        bulge = math.sin(math.pi * v) ** .75
        pts.append((mix(318, 546, v) - 46 * math.sin(2 * math.pi * v) * (.35 + .65 * abs(c)), wy + far * c * bulge + 24 * s * bulge))
    p["front" if s > 0 else "back"] = peel(pts, 9)
    return "", shade(AT[0], 1.25 - .4 * air) + zest(p)


def hoop(t):
    """3.1 s a loop: five rounds with a hula hoop made of peel."""
    f = t / .62
    sway, r0 = S(f), 8
    calm = ease((t - 1.75) / .1) * (1 - ease((t - 2.75) / .1))
    p = {**STAND, "x": AT[0] + 5 * sway, "rot": 5 * S(f + .12), "eyes": "open" if calm > .5 else "happy", "mouth": "smile" if calm > .5 else "open", "look": (3 * S(f), 0),
         "h1": (292 + 10 * sway, 150), "h2": (314 + 34 * S(f - .1), 258), "h3": (288 + 60 * S(f - .2), 286), "bow": 9 * S(f + .3),
         "lq": (318, 196), "lp": (318 + r0 * C(f), 146 + r0 * S(f)), "rq": (548, 194), "rp": (548 + r0 * C(f), 144 - r0 * S(f))}
    cx, cy, rx, ry, tilt = 432 - 20 * sway, 232, 124, 27, math.radians(7 * C(f))

    def part(a, b, m=40):
        out = []
        for i in range(m + 1):
            w = math.radians(a + (b - a) * i / m)
            x, y = rx * math.cos(w), ry * math.sin(w)
            out.append((cx + x * math.cos(tilt) - y * math.sin(tilt), cy + x * math.sin(tilt) + y * math.cos(tilt)))
        return out

    def marks(a, b):
        out = ""
        for i in range(6):
            w = (i / 6 + f) % 1 * 360
            if a <= w <= b - 6:
                out += line("M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in part(w, w + 14, 3)), "#ffffff" if i % 2 else G1, 5)
        return out
    p["back"], p["front"] = peel(part(180, 360), 10) + marks(180, 360), peel(part(0, 180), 10) + marks(0, 180)
    return "", shade(p["x"], 1.25) + zest(p)


def slide(t):
    """4.0 s: up on the P, and down where it unrolls."""
    way = bez((281, 88), (326, 82), (338, 190), (478, 183))
    out = ease((t - .55) / .45) * (1 - ease((t - 2.75) / .45))
    ramp = peel([way(i / 40 * out) for i in range(41)], 8.4) if out > .02 else ""
    T0, T1, T2 = .38, .86, 1.40  # jumps, sits on the P, lets go
    fly = {"eyes": "happy", "mouth": "open", "lp": (320, 170), "lq": (322, 208), "rp": (544, 168), "rq": (544, 206), "lf": (384, 284, 30), "rf": (482, 284, -30), "h1": (300, 96), "h2": (300, 190), "h3": (250, 220)}
    top = {**SIT, "face": 1, "x": 283, "y": 96, "lf": (400, 262, 0), "rf": (472, 262, 0), "mouth": "open"}
    if t < T0:
        p = play(t, [(0, SIT), (.22, {**STAND, "look": (3, -3)}), (T0, {"sy": .86, "sx": 1.08, "mouth": "open"})])
    elif t < T1:
        u = (t - T0) / (T1 - T0)
        a = {**STAND, **fly}
        p = {k: mix(a[k], top[k], ease((u - .6) / .4)) for k in a}
        p["x"], p["y"] = mix(400, 283, u), mix(GROUND, 96, u) - 34 * math.sin(math.pi * u)
        p["face"] = -math.cos(math.pi * ease(u * 1.2))
    elif t < T2:
        b = abs(S((t - T1) * 2.2))
        p = {**top, "dy": 43 - 5 * b * (t < T2 - .15), "eyes": "open", "bow": 8 * b, "lp": (330, 176 + 16 * b), "lq": (326, 214), "rp": (536, 176 + 16 * b), "rq": (540, 212)}
        p = {k: mix(top[k], p[k], ease((t - T1) / .12)) for k in p}
    elif t < 2.05:
        u = ((t - T2) / .65) ** 1.7
        x, y = way(.10 + .90 * u)
        x2, y2 = way(min(1, .14 + .90 * u))
        tilt = math.degrees(math.atan2(y2 - y, x2 - x + 1e-6))
        p = {**top, "x": x, "y": y + 1, "rot": .55 * tilt, "eyes": "happy", "lp": (316, 160), "lq": (320, 206), "rp": (548, 158), "rq": (546, 204), "bow": -18,
             "h1": (296, 110), "h2": (240, 170), "h3": (170, 130), "turns": 3}
        q = {**top, "x": 283, "y": 96, "lp": (330, 180), "lq": (326, 214), "rp": (536, 180), "rq": (540, 212)}
        w = ease(u / .15)
        p = {k: mix(q[k], p[k], w) if k not in ("x", "y") else p[k] for k in p}
        p["x"], p["y"] = mix(283, p["x"], ease((t - T2) / .15)), mix(96, p["y"], ease((t - T2) / .15))
    elif t < 2.55:
        u = (t - 2.05) / .5
        p = {**STAND, **fly, "face": 1, "x": 478 + 10 * u, "y": GROUND - 34 * math.sin(math.pi * u)}
        q = {**top, "x": 478, "y": GROUND, "eyes": "happy", "lp": (316, 160), "lq": (320, 206), "rp": (548, 158), "rq": (546, 204), "h1": (296, 110), "h2": (240, 170), "h3": (170, 130), "turns": 3}
        keep = p["x"], p["y"]
        p = {k: mix(q[k], p[k], ease(u / .3)) for k in p}
        p["x"], p["y"] = keep
    elif t < 2.95:
        p = play(t, [(2.55, {**STAND, "face": 1, "x": 488, "sy": .87, "sx": 1.09, "eyes": "happy", "mouth": "open"}), (2.70, {"sy": 1.04, "sx": .98}), (2.84, {"sy": 1, "sx": 1}), (2.95, {"sy": .9, "sx": 1.05})])
    elif t < 3.40:
        u = (t - 2.95) / .45
        p = {**STAND, "x": mix(488, 400, u), "y": GROUND - 26 * math.sin(math.pi * u), "eyes": "happy", "mouth": "open", "face": math.cos(math.pi * ease(u * 1.3)), "lf": (384, 284, 30), "rf": (482, 284, -30)}
    else:
        p = play(t, [(3.40, {**STAND, "sy": .88, "sx": 1.08, "eyes": "happy", "mouth": "open"}), (3.55, {"sy": 1.03, "sx": 1}), (3.70, {"sy": 1, "eyes": "open", "mouth": "smile"}), (4.0, SIT)])
    k = 1.25 - (GROUND - p["y"]) / 55
    return "", shade(p["x"], max(0, k)) + ramp + zest(p)


FILMS = {"peek": (peek, 2.5), "hi": (hello("Hi!"), 2.95), "zest": (hello("Hi! I'm Zest!"), 2.95), "sit": (sitting, .25),
         "slide": (slide, 4.05),
         "swing": (swing, 1.8), "rope": (rope, 5.2), "hoop": (hoop, 3.1)}
FROM = {"swing": HANGS, "rope": AT, "hoop": AT}  # the others: the logo


def render(svg):
    import cairosvg

    return Image.open(io.BytesIO(cairosvg.svg2png(bytestring=(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 {-OVER} {W} {H + OVER}" width="{W * SCALE:.0f}" height="{(H + OVER) * SCALE:.0f}">{svg}</svg>').encode()))).convert("RGBA")


def picture(job):
    film, i = job
    behind, front, *text = FILMS[film][0](i / FPS)
    image = Image.new("RGBA", (round(W * SCALE), round((H + OVER) * SCALE)))
    if behind:
        image = render(behind)
        tile = Image.new("L", image.size, 255)
        big = [round(v * SCALE) for v in (LEFT, TOP + OVER, LEFT + SIZE, TOP + OVER + SIZE)]
        ImageDraw.Draw(tile).rounded_rectangle((*big[:2], big[2] - 1, big[3] - 1), round(SIZE * SCALE * .2), fill=0)
        image.putalpha(ImageChops.multiply(image.getchannel("A"), tile))
    if front or text:
        image.alpha_composite(render(front + "".join(text)))
    return image


def film(pool, name):
    return pool.map(picture, [(name, i) for i in range(round(FILMS[name][1] * FPS))], 4)


if __name__ == "__main__":
    assets = Path(__file__).resolve().parent.parent / "lol_matchup_checker" / "assets"
    places = {}
    with Pool() as pool:
        for name in FILMS:
            frames, (left, top) = film(pool, name), FROM.get(name, (LEFT, TOP))
            boxes = [b for f in frames if (b := f.getbbox())]
            step = round(2 * SCALE)  # to whole points on the stage, so it fits exactly
            x0, y0 = min(b[0] for b in boxes) // step * step, min(b[1] for b in boxes) // step * step
            x1, y1 = -(-max(b[2] for b in boxes) // step) * step, -(-max(b[3] for b in boxes) // step) * step
            frames = [f.crop((x0, y0, x1, y1)) for f in frames]
            path = assets / f"home-{name}.webp"
            frames[0].save(path, save_all=True, append_images=frames[1:], duration=1000 // FPS, loop=0, quality=70, alpha_quality=65, method=4)
            places[name] = [round(x0 / SCALE) - left, round(y0 / SCALE) - OVER - top, round((x1 - x0) / SCALE), round((y1 - y0) / SCALE)]
            print(f"{path.name}: {len(frames)} pictures, {frames[0].width}x{frames[0].height}, {path.stat().st_size // 1024} KB")
    (assets / "home.json").write_text(json.dumps(places) + "\n", encoding="utf-8")
