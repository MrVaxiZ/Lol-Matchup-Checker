"""Draws the app icon (a P made of orange peel) with Pillow.

    python packaging/make_icon.py

Writes packaging/icon.ico (for the .exe) and lol_matchup_checker/assets/icon.png (window, tray, README).
"""

import math
from pathlib import Path

from PIL import Image, ImageDraw

BG, PEEL, INSIDE, LEAF = (21, 28, 36, 255), (242, 140, 40, 255), (255, 227, 184, 255), (95, 174, 87, 255)
SMOOTH = 8  # drawn that much bigger, then scaled down
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
ROOT = Path(__file__).resolve().parent.parent


def curve(*p, steps=40):
    """A Bezier curve through any number of control points."""
    out = []
    for i in range(steps + 1):
        q, t = [*p], i / steps
        while len(q) > 1:
            q = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for a, b in zip(q, q[1:])]
        out.append(q[0])
    return out


def draw(size: int) -> Image.Image:
    small = size <= 24  # hardly any pixels: fill the tile, and leave out what would only be a smudge
    n = size * SMOOTH
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, n - 1, n - 1), round(n * (0.16 if small else 0.2)), fill=BG)
    # the drawing: x from 94 to 201, y from 46 to 207
    zoom = n * (0.92 if small else 0.8) / 161
    left, top = n / 2 - 147.5 * zoom, n / 2 - 126.5 * zoom

    def at(x, y):
        return left + x * zoom, top + y * zoom

    ring = [(148 + 40 * math.cos(math.radians(a)), 117 + 40 * math.sin(math.radians(a))) for a in (180 + i / 2 for i in range(541))]
    path = [(108, 194 - i / 4) for i in range(309)] + ring

    def stroke(points, width, color):
        r = width * zoom / 2
        for x, y in (at(*p) for p in points):  # so close together that it's one smooth stroke
            d.ellipse((x - r, y - r, x + r, y + r), fill=color)

    stroke(path, 32 if small else 27, PEEL)
    stroke(path, 9.5 if small else 7.5, INSIDE)
    d.polygon([at(*p) for p in curve((150, 66), (158, 46), (182, 48)) + curve((182, 48), (178, 70), (150, 66))], fill=LEAF)
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    pictures = {size: draw(size) for size in SIZES}
    assets = ROOT / "lol_matchup_checker" / "assets"
    assets.mkdir(exist_ok=True)
    pictures[256].save(assets / "icon.png", optimize=True)
    pictures[256].save(ROOT / "packaging" / "icon.ico", sizes=[(s, s) for s in SIZES], append_images=[pictures[s] for s in SIZES[:-1]])
    print("icon written")
