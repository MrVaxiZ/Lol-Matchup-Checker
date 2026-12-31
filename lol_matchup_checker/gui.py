"""Desktop GUI for the matchup checker and the counter finder.

    python -m lol_matchup_checker.gui        (or double-click gui.cmd)

Home screen: pick "Find counters" or "Matchup sheet". Then pick a lane and click champion
icons (Riot's Data Dragon icons, cached on disk), press START and get the results as a colour-coded
table. The work is done by the same code as the command line tools, in a background thread so the
window stays responsive. The live champ select screen is in live_gui.py.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import queue
import re
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from .data import CHAMP_ALIASES, app_data_dir, champion_slug, normalize_patch
from . import single
from .models import NA
from .ugg_data import EMERALD_PLUS, RANK_LABELS, RANK_URLS, RANKS
from .window import WindowMemory, bind_window, monitors, on_screen, spot_below

# Not imported here on purpose: urllib, curl_cffi, Pillow, the Excel library, the tray. They're only
# loaded when needed, so the window shows up sooner (tests/test_startup.py keeps it that way).

# ------------------------------------------------------------------ look & feel

C = {
    "bg": "#0e1318",
    "panel": "#151c23",
    "card": "#1c252e",
    "hover": "#26323d",
    "line": "#2b3641",
    "gold": "#c8aa6e",
    "gold_dim": "#7a6a48",
    "teal": "#0ac8b9",
    "text": "#e8e6e3",
    "muted": "#8a96a3",
    "term_bg": "#090c0f",
    "term_fg": "#c9d1d9",
    "red": "#ff6b6b",
    "yellow": "#f2cc60",
    "green": "#56d364",
}
LANES = [("top", "TOP"), ("jg", "JUNGLE"), ("mid", "MID"), ("adc", "ADC"), ("sup", "SUPPORT")]
DDRAGON = "https://ddragon.leagueoflegends.com"

SUPPORT_URL = "https://buymeacoffee.com/vaxiz"


# grade -> (fill, text): the colors of the Excel sheets, but made for a dark screen
GRADES = {"S+": ("8E5BD6", "FFFFFF"), "S": ("3D7BE0", "FFFFFF"), "A": ("2B9160", "FFFFFF"), "B": ("93B83F", "10151A"),
          "C": ("DDB23F", "10151A"), "D": ("CF4458", "FFFFFF"), NA: ("2B3641", "8A96A3")}


def _cache_dir() -> Path:
    return app_data_dir()


def _get(url: str, timeout: float = 15.0) -> bytes:
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "lol-matchup-checker"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https host)
        return resp.read()


class Settings:
    """Small JSON file with the user's remembered picks and options."""

    ALWAYS_KEPT = ("live", "start_screen", "window", "skip_version", "rank", "my_rank", "tray", "tray_told", "met_zest")

    def __init__(self, path: Path | None = None):
        self.path = path or (_cache_dir() / "settings.json")
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(self.data, dict):
                self.data = {}
        except (OSError, ValueError):
            self.data = {}

    @property
    def remember(self) -> bool:
        return bool(self.data.get("remember", False))

    def save(self, remember: bool, picks: dict | None = None, options: dict | None = None) -> None:
        kept = {key: self.data[key] for key in self.ALWAYS_KEPT if self.data.get(key)}
        self.data = {"remember": remember}
        if remember:
            self.data["picks"] = picks or {}
            self.data["options"] = options or {}
        self.data.update(kept)
        self._write()

    def put(self, key: str, value) -> None:
        """Save one of the ALWAYS_KEPT settings."""
        self.data[key] = value
        self._write()

    def save_live(self, live: dict) -> None:
        """The live screen's pools and options (always kept: they're the whole point of that screen)."""
        self.data["live"] = live
        self._write()

    def _write(self) -> None:
        text = json.dumps(self.data, indent=2, ensure_ascii=False)
        try:  # into a second file first: if the PC goes off halfway, the old settings are still there
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            try:  # Windows doesn't replace a file another program is just reading
                self.path.write_text(text, encoding="utf-8")
            except OSError:
                pass


def is_frozen() -> bool:
    """True when running as the packaged .exe (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def output_dir() -> Path:
    """Where Excel files go: Documents\\Peel for the .exe (or the folder with the app's former name, if you have one),
    the current folder otherwise."""
    if is_frozen():
        docs = Path.home() / "Documents"
        docs = docs if docs.is_dir() else Path.home()
        path = docs / "LoL Matchup Checker"
        if not path.is_dir():
            path = docs / "Peel"
        path.mkdir(parents=True, exist_ok=True)
        return path
    return Path.cwd()


def asset(name: str) -> Path:
    return Path(__file__).resolve().parent / "assets" / name


# ------------------------------------------------------------------ champion icons

class ChampionCatalog:
    """Champion names + icon bytes from Riot's Data Dragon, cached under %LOCALAPPDATA%.

    The saved list and icons are used right away, so starting doesn't wait for the internet; then
    Riot is asked whether there's a newer version. Works offline once it has run with internet once."""

    def __init__(self, events: queue.Queue):
        self.events = events
        self.cache = _cache_dir()
        self.version: str | None = None
        self.checked = False  # True once Riot confirmed `version` is the newest
        self.champions: list[dict] = []  # {"id": "MonkeyKing", "name": "Wukong"}, sorted by name
        self._sent: set[str] = set()  # champions whose icon went to the window

    def start(self) -> None:
        """Load the list; called again later (the app can run for days), it only looks for a newer one."""
        self.checked = False
        threading.Thread(target=self._load, daemon=True).start()

    @staticmethod
    def _read(path: Path) -> list[dict]:
        data = json.loads(path.read_text(encoding="utf-8"))["data"]
        champions = []
        for c in data.values():
            info = c.get("info") or {}
            champions.append({"id": c["id"], "name": c["name"], "key": int(c["key"]), "tags": c.get("tags") or [],
                              "attack": info.get("attack", 0), "magic": info.get("magic", 0)})
        return sorted(champions, key=lambda c: c["name"].lower())

    def _load_saved(self) -> bool:
        """The newest champion list on disk, if there's a readable one."""
        for path in sorted(self.cache.glob("champions_*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                self.champions = self._read(path)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            self.version = path.stem.split("_", 1)[1]
            return True
        return False

    def _load(self) -> None:
        saved = bool(self.champions)
        if not saved and self._load_saved():
            saved = True
            self.events.put(("catalog", self.champions))
            self._icons(download=False)
        try:
            version = json.loads(_get(f"{DDRAGON}/api/versions.json"))[0]
            if not saved or version != self.version:
                raw = _get(f"{DDRAGON}/cdn/{version}/data/en_US/champion.json")
                tmp = self.cache / "champions.tmp"
                tmp.write_bytes(raw)
                champions = self._read(tmp)
                tmp.replace(self.cache / f"champions_{version}.json")
                changed = champions != self.champions
                self.version, self.champions = version, champions
                if changed:
                    self.events.put(("catalog", champions))
            self.checked = True
        except Exception as exc:
            if not saved:
                self.events.put(("catalog_error", f"Couldn't load the champion list from Riot ({exc})."))
                return
        self._icons(download=True)
        self._tidy()

    def _tidy(self) -> None:
        """Delete what the app doesn't use anymore: older champion lists, and leftovers of the browser mode
        that versions up to 2.1 had."""
        import shutil

        old = [p for p in self.cache.glob("champions_*.json") if p.stem != f"champions_{self.version}"]
        for path in (*old, self.cache / "matchup_cache.json"):
            with contextlib.suppress(OSError):
                path.unlink()
        for folder in self.cache.glob("browser-driver-*"):
            shutil.rmtree(folder, ignore_errors=True)

    def _icons(self, download: bool) -> None:
        """Send every icon we don't have in memory yet: from disk, or from Riot if `download`."""
        with contextlib.suppress(ImportError):
            from PIL import Image, ImageTk  # noqa: F401 - load Pillow here, so the window doesn't wait for it
        folder = self.cache / "icons"
        folder.mkdir(exist_ok=True)
        todo = [c for c in self.champions if c["name"] not in self._sent]

        def send(champ: dict) -> None:
            path = folder / f"{champ['id']}.png"
            try:
                if not path.exists():
                    if not download:
                        return
                    path.write_bytes(_get(f"{DDRAGON}/cdn/{self.version}/img/champion/{champ['id']}.png"))
                self.events.put(("icon", champ["name"], path.read_bytes()))
                self._sent.add(champ["name"])
            except Exception:
                pass  # tile keeps its text placeholder

        if todo:
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(send, todo))
            self.events.put(("icons_done",))


class IconStore:
    """PhotoImages per (champion slug, size). Must be used from the Tk thread."""

    def __init__(self):
        self.raw: dict[str, bytes] = {}
        self.images: dict[tuple[str, int], tk.PhotoImage] = {}
        self.rings: dict[tuple[int, str], object] = {}
        self._pil: bool | None = None

    @property
    def pil(self) -> bool:
        """Is Pillow available? Loaded with the first icon, not at start."""
        if self._pil is None:
            try:
                from PIL import Image, ImageTk  # noqa: F401
                self._pil = True
            except ImportError:
                self._pil = False
        return self._pil

    def add(self, name: str, data: bytes) -> None:
        self.raw[champion_slug(name)] = data

    BADGES = {"Streamer": ("S", "#e5383b"), "Pro": ("P", "#2f7de1")}

    def badge(self, status: str, size: int) -> tk.PhotoImage | None:
        """The small mark next to a name: a red S for streamers, a blue P for pros."""
        if status not in self.BADGES:
            return None
        key = (f"badge {status}", size, False)
        if key not in self.images:
            letter, color = self.BADGES[status]
            if self.pil:
                from PIL import Image, ImageDraw, ImageFont, ImageTk
                big = size * 4  # drawn big and scaled down: smooth edges
                img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
                draw = ImageDraw.Draw(img)
                draw.rounded_rectangle((0, 0, big - 1, big - 1), big * 0.24, fill=color)
                draw.text((big / 2, big / 2), letter, fill="#ffffff", font=ImageFont.load_default(big * 0.8), anchor="mm",
                          stroke_width=max(1, big // 28), stroke_fill="#ffffff")
                self.images[key] = ImageTk.PhotoImage(img.resize((size, size), Image.LANCZOS))
            else:
                self.images[key] = tk.PhotoImage(width=size, height=size)
                self.images[key].put(color, to=(0, 0, size, size))
        return self.images[key]

    def _drawn(self, key: tuple, width: int, height: int, paint) -> tk.PhotoImage | None:
        """A small shape with smooth edges (tkinter's own are jagged): painted four times as big. None without Pillow."""
        if key not in self.images and self.pil:
            from PIL import Image, ImageDraw, ImageTk
            big = Image.new("RGBA", (4 * width, 4 * height))
            paint(ImageDraw.Draw(big), 4 * width, 4 * height)
            self.images[key] = ImageTk.PhotoImage(big.resize((width, height), Image.LANCZOS))
        return self.images.get(key)

    def switch(self, on: bool, width: int, height: int) -> tk.PhotoImage | None:
        def paint(d, w, h) -> None:
            d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=C["gold"] if on else C["line"])
            gap, x = h * 0.16, w - h if on else 0
            d.ellipse((x + gap, gap, x + h - gap, h - gap), fill="#10151a" if on else C["muted"])
        return self._drawn(("switch", width, on), width, height, paint)

    def rune(self, name: str, size: int, ring: str = "") -> tk.PhotoImage | None:
        """A rune as in League: round, in color with a ring if it's taken, grey if not. None if it isn't loaded yet."""
        data = self.raw.get(champion_slug(name))
        if data is None or not self.pil:
            return self.get(name, size, grey=not ring)
        key = (name, size, ring or "off")
        if key not in self.images:
            from PIL import Image, ImageEnhance, ImageOps, ImageTk
            inner = round(size * (0.80 if ring else 0.86))
            icon = Image.open(io.BytesIO(data)).convert("RGBA").resize((inner, inner), Image.LANCZOS, reducing_gap=2.0)
            if not ring:
                alpha = icon.getchannel("A")
                icon = ImageEnhance.Brightness(ImageOps.grayscale(icon).convert("RGBA")).enhance(0.55)
                icon.putalpha(alpha)
            out = self._ring(size, ring).copy() if ring else Image.new("RGBA", (size, size))
            out.alpha_composite(icon, ((size - inner) // 2, (size - inner) // 2))
            self.images[key] = ImageTk.PhotoImage(out)
        return self.images[key]

    def _ring(self, size: int, color: str):
        """Drawn large and made smaller, so it's smooth. Only once: there are few of them, but many runes."""
        if (size, color) not in self.rings:
            from PIL import Image, ImageDraw
            big = size * 4
            ring = Image.new("RGBA", (big, big))
            ImageDraw.Draw(ring).ellipse((2, 2, big - 3, big - 3), fill=C["bg"], outline=color, width=max(6, big // 18))
            self.rings[size, color] = ring.resize((size, size), Image.LANCZOS)
        return self.rings[size, color]

    def disc(self, size: int) -> tk.PhotoImage | None:
        return self._drawn(("disc", size, False), size, size,
                           lambda d, w, h: d.ellipse((2, 2, w - 3, h - 3), fill=C["card"], outline=C["muted"], width=4))

    def blank(self, size: int) -> tk.PhotoImage:
        """Nothing, as wide as a badge: keeps names without one in line with the others."""
        return self.images.setdefault(("blank", size, False), tk.PhotoImage(width=size, height=size))

    def get(self, name: str, size: int, grey: bool = False) -> tk.PhotoImage | None:
        """Icon at `size` px; `grey=True` gives a dimmed black & white version (needs Pillow)."""
        slug = champion_slug(name)
        key = (slug, size, grey)
        if key in self.images:
            return self.images[key]
        data = self.raw.get(slug)
        if data is None:
            return None
        try:
            if self.pil:
                from PIL import Image, ImageTk
                img = Image.open(io.BytesIO(data)).convert("RGBA")
                # Riot icons have a thin dark border; crop it off for a cleaner look
                w, h = img.size
                img = img.crop((w // 20, h // 20, w - w // 20, h - h // 20)).resize((size, size), Image.LANCZOS)
                if grey:
                    from PIL import ImageEnhance, ImageOps
                    alpha = img.getchannel("A")
                    img = ImageEnhance.Brightness(ImageOps.grayscale(img).convert("RGBA")).enhance(0.6 if name.startswith("rune ") else 0.35)
                    img.putalpha(alpha)
                photo = ImageTk.PhotoImage(img)
            else:
                if grey:
                    return self.get(name, size)  # no Pillow: no greyscale, keep the colour icon
                photo = tk.PhotoImage(data=base64.b64encode(data))
                photo = photo.subsample(max(1, round(photo.width() / size)))
        except Exception:
            return None
        self.images[key] = photo
        return photo


# ------------------------------------------------------------------ small widgets

def wheel_is_buttons(widget: tk.Misc) -> bool:
    """On Linux the wheel comes as mouse buttons 4 and 5. On Windows those are the two at the side: back and forward."""
    return widget.tk.call("tk", "windowingsystem") == "x11"


class ScrollFrame(tk.Frame):
    """A vertically scrollable frame; put children in `.inner`."""

    def __init__(self, master, bg: str, **kw):
        super().__init__(master, bg=bg, **kw)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.bar.pack(side="right", fill="y")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self.bind("<Enter>", lambda e: self._wheel(True))
        self.bind("<Leave>", lambda e: self._wheel(False))

    def _wheel(self, on: bool) -> None:
        if on:
            self.bind_all("<MouseWheel>", self._on_wheel)
            if wheel_is_buttons(self):
                self.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-3, "units"))
                self.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(3, "units"))
        else:
            self.unbind_all("<MouseWheel>")
            if wheel_is_buttons(self):
                self.unbind_all("<Button-4>")
                self.unbind_all("<Button-5>")

    def _on_wheel(self, event) -> None:
        if self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(int(-event.delta / 40) or (-1 if event.delta > 0 else 1), "units")

    def to_top(self) -> None:
        self.canvas.yview_moveto(0)


@dataclass
class Run:
    """One run of "Find counters" or "Matchup sheet", kept so you can come back to its results."""
    mode: str
    names: list[str]
    lines: list[tuple[str, str | None]] = field(default_factory=list)  # what the terminal said
    outcome: tuple[int, dict, bool] | None = None  # (exit code, results, stopped) once it's done
    took: str = ""


class ChampionGrid:
    """All champions to click on. Drawn on one canvas: a widget for each of the 170 icons, names and frames took most
    of a second to make every time the page opened."""

    def __init__(self, app, parent: tk.Misc, champions: list[dict], clicked: Callable[[str], None]):
        self.app, self.clicked, px = app, clicked, app.px
        self.size, self.pad, self.gap = app._tile_size(), px(3), px(4)
        font = tkfont.Font(root=app.root, font=app.f["small"])
        # as big as labels with an icon and with a name would be
        icon, name = tk.Label(parent, width=self.size, height=self.size, bd=0, image=app.icons.blank(1)), tk.Label(parent, text="Mm", font=font)
        self.icon_size, self.line = icon.winfo_reqwidth(), name.winfo_reqheight()
        more = name.winfo_reqwidth() - font.measure("Mm")
        self.text = {c["name"]: c["name"] if len(c["name"]) <= 11 else c["name"][:10] + "…" for c in champions}
        widths = app.name_widths  # (measured while the label still has the font: without one, Tk loads it anew each time)
        for text in self.text.values():
            if text not in widths:
                widths[text] = font.measure(text) + more
        icon.destroy(), name.destroy()
        self.wide = {name: max(self.icon_size, widths[text]) for name, text in self.text.items()}
        self.cell = max(self.size, *(widths[text] for text in self.text.values())) + px(14)
        self.high = self.icon_size + px(2) + self.line + 2 * self.pad
        self.canvas = tk.Canvas(parent, bg=C["panel"], highlightthickness=0, bd=0, width=1, height=1)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Motion>", lambda e: self._point(self.at(e.x, e.y)))
        self.canvas.bind("<Leave>", lambda e: self._point(None))
        self.canvas.bind("<Button-1>", self._click)
        self.shown: list[str] = []
        self.cols, self.hover = 1, None
        self.items: dict[str, tuple[int, int, int]] = {}  # name -> (frame, name, picture) on the canvas

    def show(self, names: list[str], cols: int) -> None:
        """These ones, with so many in a row."""
        c, px, app = self.canvas, self.app.px, self.app
        if (names, cols) == (self.shown, self.cols) and self.items:
            return
        c.delete("all")
        self.items, self.shown, self.cols, self.hover = {}, names, cols, None
        row = self.high + 2 * self.gap
        for i, name in enumerate(names):
            middle, top = (i % cols) * self.cell + self.cell // 2, (i // cols) * row + self.gap
            half, y = (self.wide[name] + 2 * self.pad) // 2, top + self.pad
            left = middle - self.icon_size // 2
            frame = c.create_rectangle(middle - half, top, middle - half + self.wide[name] + 2 * self.pad, top + self.high, width=0)
            c.create_rectangle(left, y, left + self.icon_size, y + self.icon_size, width=0, fill=C["card"])
            photo = app.icons.get(name, self.size)
            spot = left + self.icon_size // 2, y + self.icon_size // 2
            picture = (c.create_image(*spot, image=photo) if photo else
                       c.create_text(*spot, text=name[:2], font=app.f["h2"], fill=C["muted"]))
            text = c.create_text(middle, y + self.icon_size + px(2) + self.line // 2, text=self.text[name], font=app.f["small"])
            self.items[name] = frame, text, picture
            self.paint(name)
        c.configure(height=max(1, -(-len(names) // cols) * row))

    def paint(self, name: str) -> None:
        if name in self.items:
            frame, text, _picture = self.items[name]
            chosen, on = name in self.app.selected, name == self.hover
            self.canvas.itemconfigure(frame, fill=C["gold"] if chosen else C["hover"] if on else C["panel"])
            self.canvas.itemconfigure(text, fill="#10151a" if chosen else C["text"] if on else C["muted"])

    def icon_came(self, name: str) -> None:
        photo = self.app.icons.get(name, self.size) if name in self.items else None
        if photo is None:
            return
        frame, text, picture = self.items[name]
        if self.canvas.type(picture) == "text":
            spot = self.canvas.coords(picture)
            self.canvas.delete(picture)
            self.items[name] = frame, text, self.canvas.create_image(*spot, image=photo)
        else:
            self.canvas.itemconfigure(picture, image=photo)

    def at(self, x: int, y: int) -> str | None:
        """Whose picture or name is there?"""
        col, row = x // self.cell, y // (self.high + 2 * self.gap)
        i = row * self.cols + col
        if not (0 <= col < self.cols and 0 <= i < len(self.shown)):
            return None
        name, top = self.shown[i], y % (self.high + 2 * self.gap) - self.gap
        inside = abs(x - col * self.cell - self.cell // 2) <= self.wide[name] // 2 + self.pad and 0 <= top < self.high
        return name if inside else None

    def follow(self) -> None:
        """The list was scrolled under the mouse."""
        if self.hover:
            x, y = self.canvas.winfo_pointerxy()
            self._point(self.at(x - self.canvas.winfo_rootx(), y - self.canvas.winfo_rooty()))

    def _click(self, event) -> None:
        name = self.at(event.x, event.y)
        if name:
            self.clicked(name)

    def _point(self, name: str | None) -> None:
        if name != self.hover:
            before, self.hover = self.hover, name
            for n in (before, name):
                if n:
                    self.paint(n)
            self.canvas.configure(cursor="hand2" if name else "")


class Popup:
    """A small box next to something while the mouse is on it. fill(box) puts the content into it."""

    def __init__(self, px: Callable[[float], int]):
        self.px = px
        self.top: tk.Toplevel | None = None
        self.key = None  # what it's about

    def show(self, by: tk.Widget, key, fill: Callable[[tk.Frame], None], x: int | None = None) -> None:
        """x: where in `by` it's about (its left side if not given)."""
        if self.open() and self.key == key:
            return
        self.hide()
        px, self.key = self.px, key
        self.top = top = tk.Toplevel(by)  # goes away with it
        top.withdraw()  # until it's in its place
        top.wm_overrideredirect(True)
        top.attributes("-topmost", True)
        box = tk.Frame(top, bg=C["card"], highlightthickness=px(1), highlightbackground=C["gold_dim"])
        box.pack()
        fill(box)
        top.update_idletasks()
        if not by.winfo_exists():  # the screen was redrawn at this very moment, and the box went with it
            self.top = None
            return
        near = on_screen(by)
        x, y = spot_below(near, (top.winfo_reqwidth(), top.winfo_reqheight()), monitors(by), px(6), near[0] + (px(10) if x is None else x))
        top.geometry(f"+{x}+{y}")
        top.deiconify()

    def open(self) -> bool:
        return bool(self.top and self.top.winfo_exists())

    def hide(self) -> None:
        if self.open():
            self.top.destroy()
        self.top = None


class FlatButton(tk.Label):
    """Label that behaves like a flat button (tk.Button ignores colours on macOS and looks dated on Windows)."""

    def __init__(self, master, text, command, *, bg=None, fg=None, hover=None, font=None, padx=14, pady=7, **kw):
        self._bg = bg or C["card"]
        self._fg = fg or C["text"]
        self._hover = hover or C["hover"]
        self._command = command
        self._enabled = True
        super().__init__(master, text=text, bg=self._bg, fg=self._fg, font=font, padx=padx, pady=pady,
                         cursor="hand2", **kw)
        self.bind("<Enter>", lambda e: self._enabled and super(FlatButton, self).configure(bg=self._hover))
        self.bind("<Leave>", lambda e: super(FlatButton, self).configure(bg=self._bg))
        self.bind("<Button-1>", lambda e: self._enabled and self._command and self._command())

    def set_colors(self, bg, fg=None, hover=None) -> None:
        self._bg, self._fg = bg, fg or self._fg
        self._hover = hover or self._hover
        self.configure(bg=self._bg, fg=self._fg)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.configure(fg=self._fg if enabled else C["muted"], cursor="hand2" if enabled else "arrow")


NEWS = "<<News>>"
MAX_ERRORS_SIZE = 200_000  # of errors.txt, then it starts again
REFRESH_HOURS = 6
MOST_PAGES = 30  # to go back to


def note_error(kind, error, trace) -> None:
    """Something went wrong in the window: write it down (errors.txt, next to the app's saved data) and go on."""
    from . import __version__
    text = "".join(traceback.format_exception(kind, error, trace))
    print(text, file=sys.stderr)
    try:
        path = app_data_dir() / "errors.txt"
        size = path.stat().st_size if path.exists() else 0
        with path.open("w" if size > MAX_ERRORS_SIZE else "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  v{__version__}\n{text}\n")
    except OSError:
        pass


class WakingQueue(queue.Queue):
    """News for the window from other threads. Wakes the window at once, so it doesn't have to keep
    looking (which costs a little CPU all day long while the app waits in the tray)."""

    def __init__(self, root: tk.Tk):
        super().__init__()
        self.root = root
        self.woken = False
        try:  # Tcl built with threads (the normal case): other threads may wake the window directly
            self.can_wake = root.tk.eval("set tcl_platform(threaded)") == "1"
        except tk.TclError:
            self.can_wake = False

    def put(self, item, *_a, **_kw) -> None:
        super().put(item)
        if self.can_wake and not self.woken:
            self.woken = True  # until the window has looked
            try:
                self.root.event_generate(NEWS, when="tail")
            except (tk.TclError, RuntimeError):  # not running yet, or closing
                self.woken = False


class QueueWriter(io.TextIOBase):
    """stdout replacement for the worker thread: forwards whole lines to the GUI."""

    def __init__(self, events: queue.Queue):
        self.events = events
        self.buf = ""

    def write(self, text: str) -> int:
        self.buf += text
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            self.events.put(("log", line))
        return len(text)

    def flush(self) -> None:
        if self.buf:
            self.events.put(("log", self.buf))
            self.buf = ""


# ------------------------------------------------------------------ sounds

# (frequency Hz, start s) per note; soft bell-like tones
_CHIMES = {
    "done": [(1046.50, 0.00), (1318.51, 0.11), (1567.98, 0.22)],  # C6 E6 G6, rising: finished
    "error": [(659.25, 0.00), (523.25, 0.16)],                    # E5 C5, falling: finished with errors
}


def make_chime(kind: str = "done", rate: int = 44100) -> bytes:
    """A short, quiet chime as WAV bytes (16-bit mono), synthesised so no sound file is needed."""
    import math
    import struct
    import wave

    notes = _CHIMES[kind]
    length = notes[-1][1] + 1.1
    samples = [0.0] * int(length * rate)
    for freq, start in notes:
        first = int(start * rate)
        for i in range(int(1.1 * rate)):
            t = i / rate
            env = min(1.0, t / 0.006) * math.exp(-t * 4.2)  # quick soft attack, bell-like decay
            # fundamental + a little octave and fifth for warmth
            v = (math.sin(2 * math.pi * freq * t) + 0.25 * math.sin(4 * math.pi * freq * t) * math.exp(-t * 6)
                 + 0.08 * math.sin(6 * math.pi * freq * t) * math.exp(-t * 9))
            if first + i < len(samples):
                samples[first + i] += env * v
    peak = max(abs(x) for x in samples) or 1.0
    volume = 0.32  # well below full scale: pleasant, not startling
    fade = int(0.05 * rate)
    for i in range(fade):  # no click at the very end
        samples[-1 - i] *= i / fade
    frames = struct.pack(f"<{len(samples)}h", *(int(x / peak * volume * 32767) for x in samples))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)
    return buf.getvalue()


def play_chime(kind: str = "done", fallback=None) -> None:
    """Play the chime without blocking the window. `fallback` (e.g. root.bell) is used if nothing else works."""
    try:
        path = _cache_dir() / f"chime_{kind}.wav"
        if not path.exists():
            path.write_bytes(make_chime(kind))
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return
        import shutil
        import subprocess
        for player in (["afplay"], ["paplay"], ["aplay", "-q"]):
            if shutil.which(player[0]):
                subprocess.Popen([*player, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
    except Exception:
        pass
    if fallback:
        fallback()


def fmt_duration(seconds: float) -> str:
    seconds = int(round(max(0.0, seconds)))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    if h:
        return f"{h}h {m:02}m"
    if m:
        return f"{m}m {s:02}s"
    return f"{s}s"


# ------------------------------------------------------------------ background job

class Job:
    """Runs the matchup sheet / counter finder (same code as the command line) in a thread."""

    def __init__(self, mode: str, argv: list[str], events: queue.Queue, champions: dict[int, str] | None = None):
        self.mode, self.argv, self.events, self.champions = mode, argv, events, champions
        self.stopping = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._thread, daemon=True).start()

    def stop(self) -> None:
        self.stopping.set()

    def _thread(self) -> None:
        writer = QueueWriter(self.events)
        collect: dict = {}
        code = 1
        with contextlib.redirect_stdout(writer), contextlib.redirect_stderr(writer):
            try:
                code = self._work(collect)
            except Exception:
                print(traceback.format_exc())
            writer.flush()
        self.events.put(("done", code, collect, self.stopping.is_set()))

    def _work(self, collect: dict) -> int:
        from . import cli, counters
        from .ugg_data import DataUnavailable, Stopped

        try:
            if self.mode == "counters":
                args = counters.build_parser().parse_args(self.argv)
                return counters.run(args, collect, champions=self.champions, stop=self.stopping)
            args = cli.build_parser().parse_args(["gen", *self.argv])
            return cli.cmd_gen(args, collect, champions=self.champions, stop=self.stopping)
        except Stopped:
            print("Stopped.")
            return 130
        except DataUnavailable as exc:
            print(f"ERROR: couldn't read u.gg's data: {exc}")
        except PermissionError as exc:
            print(f"ERROR: couldn't write {exc.filename!r}. Is it open in Excel? Close it and press START again.")
        except SystemExit:  # argparse rejected something
            print("ERROR: invalid options.")
        return 1


# ------------------------------------------------------------------ the app

class App:
    def __init__(self, root: tk.Tk, hidden: bool = False):
        self.root = root
        root.report_callback_exception = note_error
        threading.excepthook = lambda e: note_error(e.exc_type, e.exc_value, e.exc_traceback)
        self.hidden = hidden  # in the tray, no window on the screen
        self.events: queue.Queue = WakingQueue(root)
        self.icons = IconStore()
        self.catalog = ChampionCatalog(self.events)
        self.champions: list[dict] = []
        self.catalog_error: str | None = None
        self.job: Job | None = None
        self.mode = "counters"
        self.live = None  # what's going on in the League client (LiveState; created right after the window is up)
        self.draft_seen = False
        self.loaded_at = time.time()
        self.tray = None
        self.live_screen = None
        # each screen keeps its own picks: counters targets vs. the champions you play
        self.sel_by_mode: dict[str, list[str]] = {"counters": [], "matchups": []}
        self.lane_by_mode: dict[str, str | None] = {"counters": "auto", "matchups": None}
        self.selected: list[str] = self.sel_by_mode["counters"]
        self.lane: str | None = "auto"
        self.rating_filter: str | None = None
        self.running = False
        self.filter_painters: list = []
        self.settings = Settings()
        self.remember = tk.BooleanVar(value=self.settings.remember)
        self.opt_vars = {
            "patch": tk.StringVar(value=""), "min_pick": tk.StringVar(value="0.5"),
            "min_matches": tk.StringVar(value="100"), "sound": tk.BooleanVar(value=True),
        }
        rank = self.settings.data.get("rank")
        self.rank_var = tk.StringVar(value=rank if rank in RANK_LABELS else "auto")  # auto: your own rank
        self.in_tray = tk.BooleanVar(value=bool(self.settings.data.get("tray")))
        self._load_remembered()
        self.grid: ChampionGrid | None = None  # on the pages where you pick champions
        self.name_widths: dict[str, int] = {}  # how wide the names in it are
        self.font_heights: dict[str, int] = {}  # what the live screen has worked out, for the next time it opens
        self.time_fonts: dict[int, tuple] = {}
        self.live_sizes: dict[tuple, tuple] = {}
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96.0)

        families = set(tkfont.families())
        ui = next((f for f in ("Segoe UI", "SF Pro Text", "Helvetica Neue", "DejaVu Sans") if f in families), "TkDefaultFont")
        mono = next((f for f in ("Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono") if f in families), "TkFixedFont")
        self.f = {
            "title": (ui, 22, "bold"), "h1": (ui, 15, "bold"), "h2": (ui, 11, "bold"), "body": (ui, 10),
            "small": (ui, 9), "btn": (ui, 10, "bold"), "big": (ui, 13, "bold"), "mono": (mono, 9),
            "cell": (ui, 9, "bold"),
        }
        # Tk forgets a font once nothing uses it, and loading it again takes a while. These labels are never shown: with
        # them every font stays loaded. (Also Tk's own ones: it loads them for each label first, whatever font it gets.)
        self._fonts = [tk.Label(root, font=font) for font in (
            "TkDefaultFont", "TkTextFont", "TkFixedFont", "TkMenuFont", *self.f.values(), (ui, 9, "underline"), (ui, 34), (ui, 7, "bold"))]

        root.title(single.TITLE)
        root.configure(bg=C["bg"])
        try:
            self._window_icon = tk.PhotoImage(file=str(asset("icon.png")))
            root.iconphoto(True, self._window_icon)
        except (tk.TclError, OSError):
            pass
        root.minsize(self.px(960), self.px(680))
        self.window = WindowMemory(root, self.settings.data.get("window"), lambda spot: self.settings.put("window", spot))
        self.window.restore((self.px(1180), self.px(800)), (self.px(960), self.px(680)))
        self._style()

        self.screen = tk.Frame(root, bg=C["bg"])
        self.screen.pack(fill="both", expand=True)
        self.catalog.start()
        self.home_logo = self.home_zest = None  # on the front page
        self.page_zest = None  # Zest on "Find counters", "Matchup sheet" and their results
        self.page_mood = ""
        self.trail: list[tuple[str, Run | None]] = []  # the pages you've been on, for the mouse's back and forward buttons
        self.here = -1  # which one of them this is
        self.travelling = False
        self.run_shown: Run | None = None
        self.said_hi = False  # Zest, since the app was started
        self.zest_was = "", ""  # where she was on the front page the last time, and what she did there
        self.start_live = tk.BooleanVar(value=self.settings.data.get("start_screen") == "live")
        if self.start_live.get():
            self.show_live()
        else:
            self.show_home()
        if self.settings.data.get("live", {}).get("on_top"):
            root.attributes("-topmost", True)
        root.bind(NEWS, lambda e: self._look())
        bind_window(root, "<Map>", self._on_screen_again)
        self._bind_side_buttons()
        root.after(10, self._poll)
        root.after(300, self.follow_league)  # after the window is up, so it doesn't slow the start down
        from .update_gui import Updates
        self.updates = Updates(self)  # looks for a newer release on GitHub, a moment after the window is up
        single.listen(lambda: self.events.put(("show",)))
        if self.in_tray.get():
            if hidden:
                self._start_tray()  # it's all there is to see
            else:
                root.after(800, self._start_tray)
        root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _on_screen_again(self, _event=None) -> None:
        self.root.after(50, self._wake_zest)  # what's in the window comes a moment later

    def _wake_zest(self) -> None:
        if self.live_screen:
            self.live_screen.zest.wake()
        elif self.home_zest:
            self.home_zest.wake()
        elif self.page_zest:
            self.page_zest.zest.wake()

    def mascot_changed(self) -> None:
        """Zest was switched on or off (or the page has just opened)."""
        wanted = self.live.mascot.get() if self.live else (self.settings.data.get("live") or {}).get("mascot", True)
        if self.page_zest:
            self.page_zest.zest.feel(self.page_mood if wanted else "")
        if self.home_logo is None or bool(wanted) == bool(self.home_zest):
            return
        if wanted:
            from .zest_home import HomeZest
            self.home_zest = HomeZest(self, self.home_logo, self.home_cards, self.foot_left.master)
        else:
            self.home_zest.stop()
            self.home_zest = None

    # ---------------------------------------------------------------- back and forward

    def _bind_side_buttons(self) -> None:
        """The two buttons at the side of the mouse, as in a browser."""
        pairs = ((8, 9),) if wheel_is_buttons(self.root) else ((4, 5), (8, 9))  # (8 and 9: from Tk 9 on, and on Linux)
        for pair in pairs:
            for number, step in zip(pair, (-1, 1)):
                with contextlib.suppress(tk.TclError):  # this Tk doesn't know so many buttons
                    self.root.bind(f"<Button-{number}>", lambda e, step=step: self.travel(step))

    def _visited(self, page: str, run: Run | None = None) -> None:
        """A page opens. Unless you came here with back or forward, whatever was ahead is forgotten."""
        if self.travelling or self.here >= 0 and self.trail[self.here] == (page, run):
            return
        self.trail[self.here + 1:] = [(page, run)]
        del self.trail[:-MOST_PAGES]
        self.here = len(self.trail) - 1

    def travel(self, step: int) -> None:
        """-1: back to the page before, 1: forward again."""
        if self.running:  # as with "Back": stop it first
            return
        if 0 <= self.here + step < len(self.trail):
            self._open(self.here + step)
        elif step < 0:
            self.go_up()

    def go_up(self) -> None:
        """"Back" at the top: to the page this one belongs to. "Forward" brings you back here."""
        page, run = self.trail[self.here]
        if page == "home":
            return
        above = (run.mode if run else "home"), None
        if self.here > 0 and self.trail[self.here - 1] == above:
            self._open(self.here - 1)
        else:
            self.trail[self.here:] = [above, (page, run)]
            self._open(self.here)

    def _open(self, place: int) -> None:
        self.here = place
        page, run = self.trail[place]
        self.travelling = True
        try:
            if run:
                self.show_run(run)
            elif page == "live":
                self.show_live()
            elif page == "home":
                self.show_home()
            else:
                self.show_setup(page)
        finally:
            self.travelling = False

    def _zest_here(self, mood: str, spot: Callable[[str], tuple[int, str, tuple]]) -> None:
        """Zest on this page."""
        from .zest_gui import PageZest
        self.page_mood = mood
        self.page_zest = PageZest(self, spot)
        self.mascot_changed()

    def _zest_feels(self, mood: str) -> None:
        self.page_mood = mood
        self.mascot_changed()

    def px(self, n: float) -> int:
        return int(n * self.scale)

    def _style(self) -> None:
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure("TScrollbar", background=C["card"], troughcolor=C["panel"], bordercolor=C["panel"],
                    arrowcolor=C["muted"], lightcolor=C["card"], darkcolor=C["card"])
        s.map("TScrollbar", background=[("active", C["hover"])])
        s.configure("Gold.Horizontal.TProgressbar", background=C["gold"], troughcolor=C["card"],
                    bordercolor=C["card"], lightcolor=C["gold"], darkcolor=C["gold"])
        s.configure("TNotebook", background=C["bg"], borderwidth=0, tabmargins=0, bordercolor=C["line"],
                    lightcolor=C["bg"], darkcolor=C["bg"])
        s.configure("TNotebook.Tab", background=C["panel"], foreground=C["muted"], padding=(self.px(16), self.px(6)),
                    borderwidth=0, font=self.f["btn"], bordercolor=C["line"], lightcolor=C["panel"], darkcolor=C["panel"])
        s.map("TNotebook.Tab", background=[("selected", C["card"])], foreground=[("selected", C["gold"])],
              lightcolor=[("selected", C["card"])])
        s.configure("TSpinbox", fieldbackground=C["card"], background=C["card"], foreground=C["text"],
                    arrowcolor=C["muted"], bordercolor=C["line"], insertcolor=C["text"])

    def _clear(self) -> None:
        self.live_screen = None
        if self.home_zest:
            self.home_zest.stop()
        self.home_zest = self.home_logo = None
        if self.page_zest:
            self.page_zest.zest.hide()
        self.page_zest, self.run_shown = None, None
        for w in self.screen.winfo_children():
            w.destroy()
        self.grid = None
        self._support_footer()

    def _support_footer(self) -> None:
        """Small "buy me a coffee" line at the bottom of every screen."""
        bar = tk.Frame(self.screen, bg=C["bg"])
        bar.pack(side="bottom", fill="x", pady=(self.px(3), self.px(4)))
        small = self.f["small"]
        # room on both sides for what a screen has to say quietly
        self.foot_left, self.foot_right = (tk.Label(bar, text="", font=small, fg=C["muted"], bg=C["bg"]) for _ in range(2))
        self.foot_left.grid(row=0, column=0, sticky="w", padx=(self.px(18), 0))
        self.foot_right.grid(row=0, column=2, sticky="e", padx=(0, self.px(18)))
        for side in (0, 2):
            bar.grid_columnconfigure(side, weight=1, uniform="side")
        line = tk.Frame(bar, bg=C["bg"])
        line.grid(row=0, column=1)
        tk.Label(line, text="☕ ", fg=C["gold"], bg=C["bg"], font=small, padx=0).pack(side="left")
        tk.Label(line, text="If you enjoy the app and would like to support me ", fg=C["muted"], bg=C["bg"],
                 font=small, padx=0).pack(side="left")
        link = tk.Label(line, text="buy me a coffee", fg=C["gold"], bg=C["bg"], cursor="hand2", padx=0,
                        font=(small[0], small[1], "underline"))
        link.pack(side="left")
        tk.Label(line, text="!", fg=C["muted"], bg=C["bg"], font=small, padx=0).pack(side="left")
        tk.Label(line, text="  ♥ ✨", fg=C["gold"], bg=C["bg"], font=small, padx=0).pack(side="left")
        link.bind("<Enter>", lambda e: link.configure(fg=C["teal"]))
        link.bind("<Leave>", lambda e: link.configure(fg=C["gold"]))
        link.bind("<Button-1>", lambda e: self._open_support())

    def _open_support(self) -> None:
        if SUPPORT_URL:
            import webbrowser
            webbrowser.open(SUPPORT_URL)

    # ---------------------------------------------------------------- event pump

    def follow_league(self) -> None:
        """Connect to the League client, whichever screen is open: champ select can start any time."""
        if self.live is None:
            from .live_gui import LiveState
            self.live = LiveState(self)

    def refresh_if_old(self) -> None:
        """The app can wait in the tray for days: when you're about to play, look for a new patch, new
        champions and a new version of the app again."""
        if time.time() - self.loaded_at < REFRESH_HOURS * 3600 or self.running or (self.live and self.live.draft):
            return
        self.loaded_at = time.time()
        self.catalog.start()
        self.updates.check()
        if self.live:
            self.live.reload()

    def _poll(self) -> None:
        """Safety net: other threads normally wake the window themselves (WakingQueue)."""
        try:
            self._look()
        finally:  # whatever happens, look again
            with contextlib.suppress(tk.TclError):  # the window is gone: you closed the app
                self.root.after(500 if self.events.can_wake else 40, self._poll)

    def _look(self) -> None:
        """Handle everything that's new."""
        self.events.woken = False
        try:
            for _ in range(400):
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "catalog":
                    self.champions = event[1]
                    if self.live:
                        self.live.champions_changed()
                    if self.live_screen:
                        self.live_screen.redraw()
                    if hasattr(self, "grid_frame") and self.grid_frame.winfo_exists():
                        for w in self.grid_frame.winfo_children():
                            if w is not self.grid_status:
                                w.destroy()  # a newer list replaces the saved one
                        self._build_tiles()
                elif kind == "catalog_error":
                    self.root.after(30_000, self.catalog.start)  # e.g. started with Windows, before the internet was there
                    self.catalog_error = event[1]
                    if hasattr(self, "grid_status") and self.grid_status.winfo_exists():
                        self.grid_status.configure(text=event[1] + " Check your internet connection and restart.")
                elif kind == "icon":
                    self.icons.add(event[1], event[2])
                    if self.grid:
                        self.grid.icon_came(event[1])
                elif kind == "icons_done":
                    if self.live_screen:
                        self.live_screen.icons_ready()
                elif kind == "show":
                    self.show_window()
                elif kind == "quit":
                    return self.quit()
                elif kind == "update":
                    self.updates.handle(event[1], event[2])
                elif kind == "log":
                    self._log(event[1])
                elif kind == "done":
                    self._job_done(*event[1:])
            self.root.after(1, self._look)  # more than 400: let the window breathe, then go on
        except queue.Empty:
            pass
        if self.live is None:
            return
        if self.live_screen:
            self.live_screen.pump()
        else:
            self.live.news()
        if not self.live.draft:
            self.draft_seen = False
        elif not self.draft_seen:  # champ select started: open the live screen
            self.draft_seen = True
            if not self.live_screen and not self.running:
                self.show_live()
            if self.hidden:
                self.show_window(focus=False)

    # ---------------------------------------------------------------- rank

    def rank_id(self) -> str:
        """The u.gg rank whose numbers are shown."""
        chosen = self.rank_var.get()
        mine = self.settings.data.get("my_rank")
        return chosen if chosen in RANK_LABELS else mine if mine in RANK_LABELS else EMERALD_PLUS

    def rank_text(self) -> str:
        yours = self.rank_var.get() == "auto" and self.settings.data.get("my_rank") in RANK_LABELS
        return RANK_LABELS[self.rank_id()] + (" (your rank)" if yours else "")

    def rank_menu(self, parent, changed) -> tk.Menu:
        menu = self.menu(parent)

        def pick() -> None:
            self.settings.put("rank", self.rank_var.get())
            if self.live:
                self.live.rank_changed()
            changed()

        mine = RANK_LABELS.get(self.settings.data.get("my_rank"), "")
        menu.add_radiobutton(label="My rank" + (f": {mine}" if mine else " (read from League once it's open)"),
                             variable=self.rank_var, value="auto", command=pick)
        menu.add_separator()
        for rank, _url, label in RANKS:
            menu.add_radiobutton(label=label, variable=self.rank_var, value=rank, command=pick)
        return menu

    def menu(self, parent) -> tk.Menu:
        return tk.Menu(parent, tearoff=0, bg=C["card"], fg=C["text"], activebackground=C["hover"],
                       activeforeground=C["text"], selectcolor=C["gold"], font=self.f["body"], bd=0)

    # ---------------------------------------------------------------- tray

    def tray_text(self) -> str:
        from .tray import can_autostart
        return "Start with Windows and wait in the tray" if can_autostart() else "Wait in the tray when closed"

    def tray_changed(self) -> None:
        """The option was switched on or off."""
        from .tray import set_autostart
        on = self.in_tray.get()
        self.settings.put("tray", on)
        set_autostart(on)
        if on:
            self._start_tray()
        elif self.tray:
            self.tray.stop()
            self.tray = None

    def _start_tray(self) -> None:
        if self.tray:
            return
        try:
            from .tray import Tray, follow_moved_exe
            self.tray = Tray(asset("icon.png"), lambda: self.events.put(("show",)), lambda: self.events.put(("quit",)))
            follow_moved_exe()
        except Exception:  # noqa: BLE001 - no tray here (or no pystray): behave like without the option
            self.tray = None
            if self.hidden:
                self.show_window()

    def hide_window(self) -> None:
        self.save_everything()
        self.hidden = True
        self.root.withdraw()
        if not self.settings.data.get("tray_told"):
            self.settings.put("tray_told", True)
            self.tray.tell("Still running here. It opens by itself when champ select starts.")

    def show_window(self, focus: bool = True) -> None:
        """Out of the tray (or from behind other windows) to the front. Without `focus`, League keeps the keyboard."""
        root = self.root
        self.hidden = False
        self.refresh_if_old()
        self.updates.window_opened()
        root.deiconify()
        self.window.shown()
        root.lift()
        root.attributes("-topmost", True)  # Windows doesn't always let a program take the focus; this always works
        if not (self.live and self.live.on_top.get()):
            root.after(400, lambda: root.attributes("-topmost", False))
        if focus:
            root.focus_force()

    # ---------------------------------------------------------------- remembered picks

    _SAVED_OPTIONS = ("min_pick", "min_matches", "sound")

    def _load_remembered(self) -> None:
        if not self.settings.remember:
            return
        picks = self.settings.data.get("picks") or {}
        for mode in ("counters", "matchups"):
            entry = picks.get(mode) or {}
            champs = [str(c) for c in entry.get("champs") or [] if c]
            self.sel_by_mode[mode][:] = list(dict.fromkeys(champs))
            if entry.get("lane"):
                self.lane_by_mode[mode] = str(entry["lane"])
        self.selected = self.sel_by_mode[self.mode]
        self.lane = self.lane_by_mode[self.mode]
        for key, value in (self.settings.data.get("options") or {}).items():
            if key in self._SAVED_OPTIONS:
                try:
                    self.opt_vars[key].set(value)
                except (tk.TclError, KeyError):
                    pass

    def _save_remembered(self) -> None:
        picks = {mode: {"lane": self.lane_by_mode[mode], "champs": list(self.sel_by_mode[mode])}
                 for mode in ("counters", "matchups")}
        options = {key: self.opt_vars[key].get() for key in self._SAVED_OPTIONS}
        self.settings.save(self.remember.get(), picks, options)

    def save_everything(self) -> None:
        self.window.remember()
        self._save_remembered()

    def _on_close(self) -> None:
        """The window's X."""
        if self.tray:
            self.hide_window()
        else:
            self.quit()

    def quit(self) -> None:
        self.save_everything()
        if self.live:
            self.live.stop()
        if self.job:
            self.job.stop()
        if self.tray:
            self.tray.stop()
        self.root.destroy()

    # ---------------------------------------------------------------- home

    def paint_update_link(self) -> None:
        """Home screen: a newer version you skipped or put off can still be installed."""
        updates, link = getattr(self, "updates", None), getattr(self, "update_link", None)
        if updates and updates.release and link and link.winfo_exists():
            link.configure(text=f"⬆ Version {updates.release.version} is available", cursor="hand2")

    def _ask_for_update(self) -> None:
        updates = self.updates
        if updates.release and updates.busy():
            self.update_link.configure(text=f"⬆ Version {updates.release.version}: {updates.later()}")
        updates.offer()

    def save_start_screen(self) -> None:
        self.settings.put("start_screen", "live" if self.start_live.get() else "home")

    def show_live(self) -> None:
        self._visited("live")
        from .live_gui import LiveScreen
        self.live_screen = LiveScreen(self)

    def show_home(self) -> None:
        self._visited("home")
        self.live_screen = None
        self._clear()
        wrap = tk.Frame(self.screen, bg=C["bg"])
        wrap.place(relx=0.5, rely=0.45, anchor="center")
        logo = getattr(self, "_window_icon", None)
        if logo is not None:
            self._home_logo = logo.subsample(2) if self.scale < 1.5 else logo  # 128 px, 256 on high-DPI
            self.home_logo = tk.Label(wrap, image=self._home_logo, bg=C["bg"], bd=0, padx=0, pady=0, highlightthickness=0)
            self.home_logo.pack(pady=(0, self.px(10)))
        from . import __version__
        tk.Label(wrap, text=f"PEEL | v{__version__}", font=self.f["title"], fg=C["gold"], bg=C["bg"]).pack()
        tk.Label(wrap, text="Free   ·   No Ads  ·  Open Source", font=self.f["body"],
                 fg=C["muted"], bg=C["bg"]).pack(pady=(self.px(4), 0))
        self.update_link = tk.Label(wrap, font=self.f["btn"], fg=C["gold"], bg=C["bg"])
        self.update_link.pack(pady=(self.px(2), self.px(14)))
        self.update_link.bind("<Button-1>", lambda e: self._ask_for_update())
        self.paint_update_link()

        cards = tk.Frame(wrap, bg=C["bg"])
        cards.pack()
        self.home_cards = [
            self._home_card(cards, "⚔", "Find counters",
                            "Pick an enemy champion.\nSee who beats it, best first.", lambda: self.show_setup("counters")),
            self._home_card(cards, "▦", "Matchup sheet",
                            "Pick the champions you play.\nSee how each does vs every laner.", lambda: self.show_setup("matchups")),
            self._home_card(cards, "◉", "Live champ select",
                            "Reads champ select from League.\nYour best pick the moment\nyour opponent locks in.", self.show_live)]
        from .options_gui import OptionsWindow
        FlatButton(wrap, "⚙  Options", lambda: OptionsWindow(self), bg=C["bg"], fg=C["muted"], font=self.f["btn"]).pack(
            pady=(self.px(20), 0))

        def fit(_event=None) -> None:
            """A bit above the middle, but in a small window low enough that Zest's head isn't cut off (zest_home.py)."""
            high, tall = self.screen.winfo_height(), wrap.winfo_reqheight()
            top = int(0.45 * high - tall / 2)
            free = high - self.foot_left.master.winfo_reqheight() - self.px(8) - top - tall
            room = (78 * self.home_logo.winfo_reqwidth() // 128 if self.home_logo else 0) - top
            wrap.place_configure(y=max(0, min(room, free)))
            if self.home_zest:
                self.home_zest.moved()
        wrap.bind("<Configure>", fit)
        self.mascot_changed()

    def _home_card(self, parent, glyph, title, text, command) -> tk.Frame:
        card = tk.Frame(parent, bg=C["card"], width=self.px(300), height=self.px(220), cursor="hand2",
                        highlightthickness=self.px(1), highlightbackground=C["line"])
        card.pack(side="left", padx=self.px(14))
        card.pack_propagate(False)
        parts = [
            tk.Label(card, text=glyph, font=(self.f["title"][0], 34), fg=C["gold"], bg=C["card"]),
            tk.Label(card, text=title, font=self.f["h1"], fg=C["text"], bg=C["card"]),
            tk.Label(card, text=text, font=self.f["body"], fg=C["muted"], bg=C["card"], justify="center"),
        ]
        parts[0].pack(pady=(self.px(30), self.px(6)))
        parts[1].pack()
        parts[2].pack(pady=(self.px(8), 0))

        def paint(color, border):
            card.configure(bg=color, highlightbackground=border)
            for p in parts:
                p.configure(bg=color)

        for w in (card, *parts):
            w.bind("<Enter>", lambda e: paint(C["hover"], C["gold"]))
            w.bind("<Leave>", lambda e: paint(C["card"], C["line"]))
            w.bind("<Button-1>", lambda e: command())
        return card

    # ---------------------------------------------------------------- setup

    def _top_bar(self, title: str, back) -> tk.Frame:
        bar = tk.Frame(self.screen, bg=C["panel"])
        bar.pack(fill="x")
        self.back_btn = FlatButton(bar, "←  Back", back, bg=C["panel"], font=self.f["btn"])
        self.back_btn.pack(side="left", padx=self.px(8), pady=self.px(8))
        bar.title = tk.Label(bar, text=title, font=self.f["h1"], fg=C["gold"], bg=C["panel"])
        bar.title.pack(side="left", padx=self.px(8))
        return bar

    def show_setup(self, mode: str) -> None:
        self._visited(mode)
        self.mode = mode
        self.selected = self.sel_by_mode[mode]
        self.lane = self.lane_by_mode[mode]
        self._clear()
        counters_mode = mode == "counters"
        self._top_bar("Find counters" if counters_mode else "Matchup sheet", self.go_up)

        body = tk.Frame(self.screen, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=self.px(18), pady=(self.px(12), 0))

        # 1) lane
        self._step(body, "1", "Lane" + ("  (Auto = the role the champion is played in most)" if counters_mode else ""))
        lanes = tk.Frame(body, bg=C["bg"])
        lanes.pack(fill="x", pady=(self.px(4), self.px(12)))
        self.lane_btns = {}
        options = ([("auto", "AUTO")] if counters_mode else []) + LANES
        for key, label in options:
            b = FlatButton(lanes, label, lambda k=key: self._pick_lane(k), font=self.f["btn"],
                           padx=self.px(18), pady=self.px(8))
            b.pack(side="left", padx=(0, self.px(6)))
            self.lane_btns[key] = b
        self._paint_lanes()

        # 2) champions
        self._step(body, "2", "Enemy champion(s) to counter" if counters_mode else "Champions you play")
        row = tk.Frame(body, bg=C["bg"])
        row.pack(fill="x", pady=(self.px(4), self.px(6)))
        search_box = tk.Frame(row, bg=C["card"], highlightthickness=self.px(1), highlightbackground=C["line"],
                              highlightcolor=C["gold"])
        search_box.pack(side="left")
        tk.Label(search_box, text="🔍", bg=C["card"], fg=C["muted"], font=self.f["body"]).pack(side="left", padx=(self.px(8), 0))
        self.search = tk.StringVar()
        entry = tk.Entry(search_box, textvariable=self.search, bg=C["card"], fg=C["text"], insertbackground=C["text"],
                         relief="flat", font=self.f["body"], width=26, highlightthickness=0)
        entry.pack(side="left", ipady=self.px(6), padx=self.px(8))
        entry.bind("<Return>", lambda e: self._search_enter())
        entry.bind("<Escape>", lambda e: self.search.set(""))
        self.search.trace_add("write", lambda *a: self._filter_tiles())
        entry.focus_set()

        self.sel_strip = tk.Frame(row, bg=C["bg"])
        self.sel_strip.pack(side="left", fill="x", expand=True, padx=(self.px(14), 0))

        self.grid_scroll = ScrollFrame(body, bg=C["panel"])
        self.grid_scroll.pack(fill="both", expand=True)
        self.grid_frame = self.grid_scroll.inner
        self.grid_status = tk.Label(self.grid_frame, text=self.catalog_error or "Loading champions from Riot…",
                                    fg=C["muted"], bg=C["panel"], font=self.f["body"])
        self.grid_status.grid(row=0, column=0, padx=self.px(20), pady=self.px(20))
        self.grid_scroll.canvas.bind("<Configure>", self._on_grid_resize, add="+")
        self.grid_frame.bind("<Configure>", lambda e: self.grid and self.grid.follow(), add="+")
        if self.champions:
            self._build_tiles()

        # 3) options + start
        bottom = tk.Frame(self.screen, bg=C["panel"])
        bottom.pack(fill="x", side="bottom")
        opt_rows = tk.Frame(bottom, bg=C["panel"])
        opt_rows.pack(side="left", padx=self.px(18), pady=self.px(8))
        opts = tk.Frame(opt_rows, bg=C["panel"])
        opts.pack(anchor="w")
        checks = tk.Frame(opt_rows, bg=C["panel"])
        checks.pack(anchor="w", pady=(self.px(6), 0))
        v = self.opt_vars
        self._opt_entry(opts, "Patch", v["patch"], 7, "blank = latest")
        self._opt_entry(opts, "Min pick %", v["min_pick"], 4)
        if counters_mode:
            self._opt_entry(opts, "Min games", v["min_matches"], 5)
        rank_btn = FlatButton(opts, "", None, font=self.f["body"], padx=self.px(10), pady=self.px(3))

        def paint_rank() -> None:
            rank_btn.configure(text=f"Rank: {self.rank_text()}  ▾")

        rank_btn._command = lambda: self.rank_menu(rank_btn, paint_rank).tk_popup(
            rank_btn.winfo_rootx(), rank_btn.winfo_rooty())
        paint_rank()
        rank_btn.pack(side="left", padx=(self.px(14), 0))
        for label, var, command in (("Remember my picks", self.remember, self._save_remembered),
                                    ("Sound when done", v["sound"], None)):
            tk.Checkbutton(checks, text=label, variable=var, command=command, bg=C["panel"], fg=C["text"],
                           selectcolor=C["card"], activebackground=C["panel"], activeforeground=C["text"],
                           font=self.f["body"], highlightthickness=0, bd=0).pack(side="left", padx=(self.px(10), 0))

        go = tk.Frame(bottom, bg=C["panel"])
        go.pack(side="right", padx=self.px(18), pady=self.px(8))
        self.start_btn = FlatButton(go, "START  ▶", self.start_job, bg=C["gold"], fg="#10151a", hover="#e0c48a",
                                    font=self.f["big"], padx=self.px(34), pady=self.px(10))
        self.start_btn.pack()
        self.start_hint = tk.Label(go, text="", fg=C["muted"], bg=C["panel"], font=self.f["small"])
        self.start_hint.pack(pady=(self.px(3), 0))
        self._refresh_selection()

        def spot(_mood: str) -> tuple[int, str, tuple]:
            """Right of the lanes, above the search."""
            room = row.winfo_y() - self.px(4)
            free = body.winfo_width() - lanes.winfo_reqwidth()
            if room < self.px(60) or free < self.px(170):
                return 0, "", ()
            return min(room, self.px(104)), C["bg"], (("in_", row), ("relx", 1.0), ("rely", 0.0), ("x", -self.px(6)), ("y", -self.px(2)), ("anchor", "se"))
        self._zest_here("seek" if counters_mode else "notes", spot)
        body.bind("<Configure>", self._zest_moves)

    def _step(self, parent, num, text) -> None:
        row = tk.Frame(parent, bg=C["bg"])
        row.pack(fill="x")
        tk.Label(row, text=num, font=self.f["h2"], fg="#10151a", bg=C["gold"], width=2).pack(side="left")
        tk.Label(row, text=text, font=self.f["h2"], fg=C["text"], bg=C["bg"]).pack(side="left", padx=self.px(8))

    def _opt_entry(self, parent, label, var, width, hint=None) -> None:
        tk.Label(parent, text=label, fg=C["muted"], bg=C["panel"], font=self.f["body"]).pack(side="left", padx=(self.px(10), self.px(4)))
        e = tk.Entry(parent, textvariable=var, width=width, bg=C["card"], fg=C["text"], insertbackground=C["text"],
                     relief="flat", font=self.f["body"], justify="center", highlightthickness=self.px(1),
                     highlightbackground=C["line"], highlightcolor=C["gold"])
        e.pack(side="left", ipady=self.px(3))
        if hint:
            e.bind("<FocusIn>", lambda ev: self.start_hint.configure(text=hint))
            e.bind("<FocusOut>", lambda ev: self._refresh_selection())

    def _pick_lane(self, key: str) -> None:
        self.lane = key
        self.lane_by_mode[self.mode] = key
        self._paint_lanes()
        self._refresh_selection()

    def _paint_lanes(self) -> None:
        for key, b in self.lane_btns.items():
            if key == self.lane:
                b.set_colors(C["gold"], "#10151a", "#e0c48a")
            else:
                b.set_colors(C["card"], C["text"], C["hover"])

    # ---- champion grid

    def _tile_size(self) -> int:
        return self.px(58)

    def _build_tiles(self) -> None:
        self.grid_status.grid_forget()
        self.grid = ChampionGrid(self, self.grid_frame, self.champions, self._toggle)
        self._on_grid_resize()

    def _on_grid_resize(self, event=None) -> None:
        if self.grid:
            width = event.width if event else self.grid_scroll.canvas.winfo_width()
            if width > 1:  # else it isn't on the screen yet
                self._filter_tiles(max(1, width // self.grid.cell))

    def _visible(self) -> list[str]:
        q = champion_slug(self.search.get()) if hasattr(self, "search") else ""
        alias = CHAMP_ALIASES.get(self.search.get().strip().lower()) if q else None
        return [c["name"] for c in self.champions
                if not q or q in champion_slug(c["name"]) or (alias and c["name"] == alias)]

    def _filter_tiles(self, cols: int = 0) -> None:
        if not self.grid:
            return
        before = self.grid.shown, self.grid.cols
        self.grid.show(self._visible(), cols or self.grid.cols)
        if (self.grid.shown, self.grid.cols) != before:
            self.grid_scroll.to_top()

    def _search_enter(self) -> None:
        visible = self._visible()
        if len(visible) >= 1 and self.search.get().strip():
            self._toggle(visible[0])
            self.search.set("")

    def _toggle(self, name: str) -> None:
        if name in self.selected:
            self.selected.remove(name)
        else:
            self.selected.append(name)
        if self.grid:
            self.grid.paint(name)
        self._refresh_selection()

    def _refresh_selection(self) -> None:
        if not hasattr(self, "sel_strip") or not self.sel_strip.winfo_exists():
            return
        for w in self.sel_strip.winfo_children():
            w.destroy()
        if not self.selected:
            tk.Label(self.sel_strip, text="Click icons to select · Enter picks the first match",
                     fg=C["muted"], bg=C["bg"], font=self.f["body"]).pack(side="left")
        for name in self.selected:
            chip = tk.Frame(self.sel_strip, bg=C["card"], cursor="hand2")
            chip.pack(side="left", padx=(0, self.px(6)))
            photo = self.icons.get(name, self.px(24))
            parts = []
            if photo:
                parts.append(tk.Label(chip, image=photo, bg=C["card"]))
            parts.append(tk.Label(chip, text=f"{name}  ✕", fg=C["text"], bg=C["card"], font=self.f["body"]))
            for p in parts:
                p.pack(side="left", padx=(self.px(4), 0), pady=self.px(2))
            for w in (chip, *parts):
                w.bind("<Button-1>", lambda e, n=name: self._toggle(n))
        if self.selected:
            FlatButton(self.sel_strip, "Clear", self._clear_selection, bg=C["bg"], fg=C["muted"],
                       font=self.f["body"], padx=self.px(6), pady=self.px(2)).pack(side="left")

        ok, hint = self._ready()
        self.start_btn.set_enabled(ok)
        self.start_btn.set_colors(C["gold"] if ok else C["card"], "#10151a" if ok else C["muted"],
                                  "#e0c48a" if ok else C["card"])
        self.start_hint.configure(text=hint, fg=C["muted"])

    def _clear_selection(self) -> None:
        names = list(self.selected)
        self.selected.clear()
        for n in names:
            if self.grid:
                self.grid.paint(n)
        self._refresh_selection()

    def _ready(self) -> tuple[bool, str]:
        if not self.lane:
            return False, "Pick a lane"
        if not self.selected:
            return False, "Pick at least one champion"
        n = len(self.selected)
        return True, f"{n} champion{'s' if n > 1 else ''} · {n} download{'s' if n > 1 else ''} from u.gg"

    # ---------------------------------------------------------------- run

    def _argv(self) -> list[str] | None:
        v = self.opt_vars
        argv: list[str] = []
        try:
            min_pick = float((v["min_pick"].get() or "0.5").replace(",", "."))
        except ValueError:
            self.start_hint.configure(text="Min pick % must be a number", fg=C["red"])
            return None
        argv += ["--rank", RANK_URLS[self.rank_id()], "--min-pick-rate", str(max(0.0, min_pick))]
        if v["patch"].get().strip():
            argv += ["--patch", v["patch"].get().strip()]
        if self.mode == "counters":
            try:
                min_matches = int(v["min_matches"].get() or 100)
            except ValueError:
                self.start_hint.configure(text="Min games must be a number", fg=C["red"])
                return None
            argv = [*self.selected, *argv, "--min-matches", str(max(0, min_matches)), "--top", "15",
                    "--out", str(output_dir() / "Counters.xlsx")]
            if self.lane != "auto":
                argv += ["--lane", self.lane]
        else:
            argv = ["--lane", self.lane, "--champs", *self.selected, *argv, "--out", str(output_dir() / "Matchups.xlsx")]
        if v["patch"].get().strip():
            try:
                normalize_patch(v["patch"].get())
            except ValueError:
                self.start_hint.configure(text="Patch looks like 26.18 (or leave it blank)", fg=C["red"])
                return None
        return argv

    def start_job(self) -> None:
        ok, _ = self._ready()
        if not ok or self.job:
            return
        argv = self._argv()
        if argv is None:
            return
        self._save_remembered()
        self.show_run()
        self._log("$ " + ("lol-counters " if self.mode == "counters" else "lol-matchup gen ")
                  + " ".join(f'"{a}"' if " " in a else a for a in argv), "cmd")
        self.job = Job(self.mode, argv, self.events, {c["key"]: c["name"] for c in self.champions})
        self.job.start()

    def _zest_moves(self, _event=None) -> None:
        if self.page_zest:
            self.page_zest.zest.look_around()

    def show_run(self, old: Run | None = None) -> None:
        """A run that starts now, or an old one with its results."""
        run = old or Run(self.mode, list(self.selected))
        self.mode = run.mode
        self._visited("run", run)
        self._clear()
        self.run_shown = run
        title = ("Counters: " if self.mode == "counters" else "Matchups: ") + ", ".join(run.names)
        title = title if len(title) < 60 else title[:57] + "…"
        bar = self._top_bar(title, self.go_up)
        self.back_btn.set_enabled(False)

        self.stop_btn = FlatButton(bar, "■  Stop", self._stop, bg=C["panel"], fg=C["red"], font=self.f["btn"])
        self.stop_btn.pack(side="right", padx=self.px(8))
        self.excel_btn = FlatButton(bar, "Open Excel", self._open_excel, bg=C["panel"], font=self.f["btn"])
        self.excel_btn.pack(side="right", padx=self.px(4))
        self.excel_btn.set_enabled(False)
        self.excel_path = None

        status = tk.Frame(self.screen, bg=C["bg"])
        status.pack(fill="x", padx=self.px(18), pady=(self.px(10), self.px(6)))
        line = tk.Frame(status, bg=C["bg"])
        line.pack(fill="x")
        self.time_lbl = tk.Label(line, text="", fg=C["gold"], bg=C["bg"], font=self.f["h2"], anchor="e")
        self.time_lbl.pack(side="right")
        self.status_lbl = tk.Label(line, text="Getting data from u.gg…",
                                   fg=C["text"], bg=C["bg"], font=self.f["body"], anchor="w")
        self.status_lbl.pack(side="left", fill="x")
        self.started = time.monotonic()
        self.running = old is None
        self._tick()
        self.progress = ttk.Progressbar(status, mode="indeterminate", style="Gold.Horizontal.TProgressbar")
        self.progress.pack(fill="x", pady=(self.px(6), 0))
        self.progress.start(12)

        self.tabs = ttk.Notebook(self.screen)
        self.tabs.pack(fill="both", expand=True, padx=self.px(18), pady=(self.px(4), self.px(14)))
        term_wrap = tk.Frame(self.tabs, bg=C["term_bg"])
        self.term = tk.Text(term_wrap, bg=C["term_bg"], fg=C["term_fg"], insertbackground=C["term_fg"],
                            font=self.f["mono"], relief="flat", wrap="word", padx=self.px(12), pady=self.px(10),
                            state="disabled", highlightthickness=0)
        sb = ttk.Scrollbar(term_wrap, command=self.term.yview)
        self.term.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.term.pack(fill="both", expand=True)
        for tag, color in (("cmd", C["teal"]), ("err", C["red"]), ("warn", C["yellow"]), ("ok", C["green"]),
                           ("head", C["gold"]), ("dim", C["muted"])):
            self.term.tag_configure(tag, foreground=color)
        self.tabs.add(term_wrap, text="Terminal")
        self.results_tab = tk.Frame(self.tabs, bg=C["bg"])
        self.tabs.add(self.results_tab, text="Results", state="disabled")
        self.result_lists: list[ScrollFrame] = []
        self.term.tag_configure("all", rmargin=self.px(190))  # so nothing gets under Zest
        self._zest_here("loading", self._zest_at_results)
        self.tabs.bind("<<NotebookTabChanged>>", self._zest_moves)
        back_width = self.back_btn.winfo_reqwidth()

        def fit_title(_event=None) -> None:
            """Room for the buttons, and for Zest."""
            others = sum(b.winfo_reqwidth() for b in (self.excel_btn, self.stop_btn)) + back_width
            text, room = title, bar.winfo_width() - others - self.px(150)
            bar.title.configure(text=text)
            while bar.title.winfo_reqwidth() > room > 0 and len(text) > 12:
                text = text[:-2].rstrip("…, ") + "…"
                bar.title.configure(text=text)
        bar.bind("<Configure>", fit_title)
        self.tabs.bind("<Configure>", self._zest_moves)
        if old:
            for line, tag in old.lines:
                self._write(line, tag)
            self._show_outcome(old)

    def _add_results(self, scroll: ScrollFrame) -> None:
        self.result_lists.append(scroll)
        for event in ("<Map>", "<Configure>"):
            scroll.canvas.bind(event, self._zest_moves, add="+")

    def _zest_at_results(self, mood: str) -> tuple[int, str, tuple]:
        """In the corner of the terminal, next to the results if they leave room, or else in the bar at the top."""
        px = self.px
        if self.term.winfo_viewable():
            if self.term.winfo_height() >= px(180):
                return px({"ready": 150, "calm": 90}.get(mood, 116)), C["term_bg"], (
                    ("in_", self.term), ("relx", 1.0), ("rely", 1.0), ("x", -px(14)), ("y", -px(10)), ("anchor", "se"))
        else:
            shown = next((x for x in self.result_lists if x.canvas.winfo_viewable()), None)
            if shown is None:  # they're about to come: she looks again then
                return 0, "", ()
            area = shown.canvas
            if area.winfo_width() - shown.inner.winfo_reqwidth() >= px(150) and area.winfo_height() >= px(170):
                return px({"ready": 150, "calm": 90}.get(mood, 104)), C["panel"], (
                    ("in_", area), ("relx", 1.0), ("rely", 1.0), ("x", -px(12)), ("y", -px(8)), ("anchor", "se"))
        if mood == "ready":  # too small for a jump
            self.root.after_idle(lambda: self.page_mood == "ready" and self._zest_feels("calm"))
        return min(px(44), self.excel_btn.master.winfo_height()), C["panel"], (("in_", self.excel_btn), ("relx", 0.0), ("rely", 0.5), ("x", -px(8)), ("y", 0), ("anchor", "e"))

    _PROGRESS = re.compile(r"^\[(\d+)/(\d+)\]")

    def _log(self, line: str, tag: str | None = None) -> None:
        if not hasattr(self, "term") or not self.term.winfo_exists():
            return
        if tag is None:
            low = line.lower()
            if "error" in low or "failed" in low or "traceback" in low:
                tag = "err"
            elif "warning" in low or "skipp" in low or "not found" in low or "note:" in low:
                tag = "warn"
            elif line.startswith("===") or line.startswith("Excel saved"):
                tag = "head"
            elif "recognized" in low or line.startswith("u.gg is showing"):
                tag = "ok"
        if self.run_shown:
            self.run_shown.lines.append((line, tag))
        self._write(line, tag)

        m = self._PROGRESS.match(line)
        if m:
            done, total = int(m.group(1)), int(m.group(2))
            if str(self.progress.cget("mode")) != "determinate":
                self.progress.stop()
                self.progress.configure(mode="determinate")
            self.progress.configure(maximum=total, value=done)
            self.status_lbl.configure(text=f"Downloading from u.gg…  {done} of {total}")

    def _write(self, line: str, tag: str | None) -> None:
        """A line in the terminal."""
        at_bottom = self.term.yview()[1] > 0.98
        self.term.configure(state="normal")
        self.term.insert("end", line + "\n", ("all", tag) if tag else ("all",))
        self.term.configure(state="disabled")
        if at_bottom:
            self.term.see("end")

    def _tick(self) -> None:
        """The time next to the progress bar, every second while a job is running."""
        if self.running and self.time_lbl.winfo_exists():
            self.time_lbl.configure(text=fmt_duration(time.monotonic() - self.started))
            self.root.after(1000, self._tick)

    def _stop(self) -> None:
        if self.job:
            self.job.stop()
            self.status_lbl.configure(text="Stopping…")
            self.stop_btn.set_enabled(False)

    def _open_excel(self) -> None:
        if not self.excel_path:
            return
        path = str(self.excel_path)
        try:
            if sys.platform == "win32":
                os.startfile(path)  # noqa: S606
            elif sys.platform == "darwin":
                os.system(f'open "{path}"')  # noqa: S605
            else:
                os.system(f'xdg-open "{path}" >/dev/null 2>&1 &')  # noqa: S605
        except OSError as exc:
            self._log(f"Couldn't open Excel: {exc}", "err")

    def _job_done(self, code: int, collect: dict, stopped: bool) -> None:
        self.job = None
        self.running = False
        if not hasattr(self, "progress") or not self.progress.winfo_exists() or not self.run_shown:
            return
        if not stopped and self.opt_vars["sound"].get():
            play_chime("done" if collect else "error", fallback=self.root.bell)
        self.run_shown.outcome, self.run_shown.took = (code, collect, stopped), fmt_duration(time.monotonic() - self.started)
        self._show_outcome(self.run_shown)

    def _show_outcome(self, run: Run) -> None:
        _code, collect, stopped = run.outcome or (1, {}, True)
        self.progress.stop()
        self.progress.configure(mode="determinate", maximum=1, value=1 if collect else 0)
        self.back_btn.set_enabled(True)
        self.stop_btn.set_enabled(False)
        self.excel_path = collect.get("excel")
        self.excel_btn.set_enabled(bool(self.excel_path))
        self.time_lbl.configure(text=f"Stopped after {run.took}" if stopped else f"Finished in {run.took}")
        self._zest_feels("ready" if collect and not stopped else "calm")
        if stopped:
            self.status_lbl.configure(text="Stopped.", fg=C["yellow"])
            return
        if not collect:
            self.status_lbl.configure(text="Finished without results, see the terminal for details.", fg=C["red"])
            return
        self.status_lbl.configure(text="Done!  Excel saved to " + str(self.excel_path), fg=C["green"])
        self.tabs.tab(1, state="normal")
        self.rating_filter = None
        self.filter_painters = []
        if self.mode == "counters":
            self._show_counter_results(collect)
        else:
            self._show_matchup_results(collect)
        self.tabs.select(1)

    # ---------------------------------------------------------------- results

    def _rating_badge(self, parent, rating: str, text: str | None = None, width: int = 4) -> tk.Label:
        return tk.Label(parent, **self.rating_look(rating, text, width))

    def rating_look(self, rating: str, text: str | None = None, width: int = 4) -> dict:
        fill, font = GRADES.get(rating, GRADES[NA])
        return {"text": text or rating, "bg": f"#{fill}", "fg": f"#{font}", "font": self.f["cell"], "width": width}

    # ---- rating filter: click a rating in the legend to highlight only those, click again to reset

    def _shown(self, rating: str | None) -> bool:
        return self.rating_filter is None or rating == self.rating_filter

    def _set_rating_filter(self, rating: str) -> None:
        self.rating_filter = None if self.rating_filter == rating else rating
        for paint in list(self.filter_painters):
            try:
                paint()
            except tk.TclError:  # widget from an old results page
                self.filter_painters.remove(paint)

    def _make_filter_click(self, widget, rating: str) -> None:
        """Clicking a rating cell in the results works like clicking that rating in the legend."""
        widget.configure(cursor="hand2")
        widget.bind("<Button-1>", lambda e: self._set_rating_filter(rating))

    def _legend(self, parent) -> None:
        row = tk.Frame(parent, bg=C["bg"])
        row.pack(fill="x", pady=(self.px(8), 0))
        for rating, label in (("D", "< 49%"), ("C", "49–51 skill matchup"), ("B", "51–53"), ("A", "53–55"), ("S", "55–60"), ("S+", "60%+")):
            fill, font = GRADES[rating]
            ring = tk.Frame(row, bg=C["bg"], padx=self.px(2), pady=self.px(2), cursor="hand2")
            ring.pack(side="left")
            badge = self._rating_badge(ring, rating, width=3)
            badge.configure(cursor="hand2")
            badge.pack()
            text = tk.Label(row, text=label, fg=C["muted"], bg=C["bg"], font=self.f["small"], cursor="hand2")
            text.pack(side="left", padx=(self.px(3), self.px(10)))

            def paint(rating=rating, fill=fill, font=font, ring=ring, badge=badge, text=text):
                active = self.rating_filter == rating
                on = self._shown(rating)
                ring.configure(bg=C["text"] if active else C["bg"])
                badge.configure(bg=f"#{fill}" if on else C["card"], fg=f"#{font}" if on else C["muted"])
                text.configure(fg=C["text"] if active else C["muted"])

            for w in (ring, badge, text):
                w.bind("<Button-1>", lambda e, r=rating: self._set_rating_filter(r))
            self.filter_painters.append(paint)
            paint()
        hint = tk.Label(row, text="← click a grade to show only those",
                        fg=C["muted"], bg=C["bg"], font=self.f["small"])
        hint.pack(side="left", padx=(self.px(6), 0))

    def _show_counter_results(self, collect: dict) -> None:
        from .counters import rank_counters

        results = collect["results"]
        min_matches = collect.get("min_matches", 100)
        holder = self.results_tab
        if len(results) > 1:
            nb = ttk.Notebook(holder)
            nb.pack(fill="both", expand=True)
            nb.bind("<<NotebookTabChanged>>", self._zest_moves)
        for result in results:
            page = tk.Frame(nb if len(results) > 1 else holder, bg=C["bg"])
            if len(results) > 1:
                nb.add(page, text=f"{result.target} ({result.lane.value})")
            else:
                page.pack(fill="both", expand=True)

            head = tk.Frame(page, bg=C["bg"])
            head.pack(fill="x", pady=(self.px(10), self.px(6)))
            photo = self.icons.get(result.target, self.px(48))
            if photo:
                tk.Label(head, image=photo, bg=C["bg"]).pack(side="left", padx=(0, self.px(10)))
            txt = tk.Frame(head, bg=C["bg"])
            txt.pack(side="left")
            tk.Label(txt, text=f"Best counters vs {result.target}", font=self.f["h1"], fg=C["text"], bg=C["bg"]).pack(anchor="w")
            tk.Label(txt, text=f"{result.lane.value} · {collect.get('rank')} · patch {collect.get('patch')} · win rate of the counter against "
                               f"{result.target}", font=self.f["body"], fg=C["muted"], bg=C["bg"]).pack(anchor="w")
            self._legend(page)

            reliable, thin = rank_counters(result.matchups, min_matches)
            scroll = ScrollFrame(page, bg=C["panel"])
            scroll.pack(fill="both", expand=True, pady=(self.px(8), 0))
            self._add_results(scroll)
            grid = scroll.inner
            for col, (label, anchor) in enumerate((("#", "e"), ("", "w"), ("Champion", "w"), ("Win rate", "w"),
                                                   ("", "e"), ("Games", "e"), ("Rating", ""))):
                tk.Label(grid, text=label, fg=C["muted"], bg=C["panel"], font=self.f["small"]).grid(
                    row=0, column=col, sticky=anchor, padx=self.px(6), pady=(self.px(8), self.px(2)))
            r = 1
            for i, m in enumerate(reliable, start=1):
                self._counter_row(grid, r, str(i), m, dim=False)
                r += 1
            if thin:
                tk.Label(grid, text=f"Under {min_matches} games (not enough data to trust)", fg=C["muted"],
                         bg=C["panel"], font=self.f["h2"]).grid(row=r, column=0, columnspan=7, sticky="w",
                                                              padx=self.px(10), pady=(self.px(14), self.px(4)))
                r += 1
                for m in thin:
                    self._counter_row(grid, r, "", m, dim=True)
                    r += 1
            grid.grid_columnconfigure(7, weight=1)

    def _counter_row(self, grid, r: int, rank: str, m, dim: bool) -> None:
        pad = {"padx": self.px(6), "pady": self.px(3)}
        size = self.px(32)
        rank_lbl = tk.Label(grid, text=rank, bg=C["panel"], font=self.f["h2"])
        rank_lbl.grid(row=r, column=0, sticky="e", **pad)
        icon = tk.Label(grid, bg=C["panel"])
        icon.grid(row=r, column=1, **pad)
        name = tk.Label(grid, text=m.champ_playing, bg=C["panel"], font=self.f["h2"])
        name.grid(row=r, column=2, sticky="w", **pad)

        bar_w, bar_h = self.px(260), self.px(12)
        bar = tk.Canvas(grid, width=bar_w, height=bar_h, bg=C["card"], highlightthickness=0)
        lo, hi = 40.0, 65.0  # bar range in win-rate %
        frac = min(1.0, max(0.0, (m.win_rate - lo) / (hi - lo)))
        rect = bar.create_rectangle(0, 0, int(bar_w * frac), bar_h, width=0)
        mid = int(bar_w * (50 - lo) / (hi - lo))
        bar.create_line(mid, 0, mid, bar_h, fill=C["muted"], dash=(2, 2))
        bar.grid(row=r, column=3, sticky="w", **pad)
        wr = tk.Label(grid, text=f"{m.win_rate:.2f}%", bg=C["panel"], font=self.f["h2"])
        wr.grid(row=r, column=4, sticky="e", **pad)
        games = tk.Label(grid, text=f"{m.matches:,}", fg=C["muted"], bg=C["panel"], font=self.f["body"])
        games.grid(row=r, column=5, sticky="e", **pad)
        badge = self._rating_badge(grid, m.rating)
        badge.grid(row=r, column=6, **pad)
        self._make_filter_click(badge, m.rating)
        fill, font = GRADES[m.rating]

        def paint():
            on = self._shown(m.rating)
            bright = on and not dim
            rank_lbl.configure(fg=C["gold"] if on and rank and int(rank) <= 3 else C["muted"] if on else C["line"])
            photo = self.icons.get(m.champ_playing, size, grey=not on)
            if photo:
                icon.configure(image=photo)
            name.configure(fg=C["text"] if bright else C["muted"] if on else C["line"])
            wr.configure(fg=C["text"] if bright else C["muted"] if on else C["line"])
            games.configure(fg=C["muted"] if on else C["line"])
            bar.itemconfigure(rect, fill=f"#{fill}" if bright else C["line"] if on else C["hover"])
            badge.configure(bg=f"#{fill}" if on else C["card"], fg=f"#{font}" if on else C["line"])

        self.filter_painters.append(paint)
        paint()

    def _show_matchup_results(self, collect: dict) -> None:
        mine = collect["my_champs"]
        lookup = {(m.champ_playing, m.champ_against): m for m in collect["matchups"]}
        enemies = sorted(collect["lane_champs"], key=str.lower)

        page = self.results_tab
        head = tk.Frame(page, bg=C["bg"])
        head.pack(fill="x", pady=(self.px(10), 0))
        tk.Label(head, text=f"Your {collect['lane'].value} matchups", font=self.f["h1"], fg=C["text"],
                 bg=C["bg"]).pack(side="left")
        tk.Label(head, text=f"  {collect.get('rank')} · patch {collect.get('patch')} · your win rate vs each enemy · best pick on the right",
                 font=self.f["body"], fg=C["muted"], bg=C["bg"]).pack(side="left", pady=(self.px(4), 0))
        filt = tk.StringVar()
        fbox = tk.Frame(head, bg=C["card"])
        fbox.pack(side="right")
        tk.Label(fbox, text="🔍", bg=C["card"], fg=C["muted"]).pack(side="left", padx=(self.px(6), 0))
        tk.Entry(fbox, textvariable=filt, bg=C["card"], fg=C["text"], insertbackground=C["text"], relief="flat",
                 font=self.f["body"], width=18, highlightthickness=0).pack(side="left", ipady=self.px(4), padx=self.px(6))
        self._legend(page)

        scroll = ScrollFrame(page, bg=C["panel"])
        scroll.pack(fill="both", expand=True, pady=(self.px(8), 0))
        self._add_results(scroll)
        grid = scroll.inner
        pad = {"padx": self.px(3), "pady": self.px(2)}

        tk.Label(grid, text="Enemy", fg=C["muted"], bg=C["panel"], font=self.f["small"]).grid(row=0, column=1, sticky="w", **pad)
        for j, champ in enumerate(mine):
            cell = tk.Frame(grid, bg=C["panel"])
            cell.grid(row=0, column=3 + j, **pad)
            photo = self.icons.get(champ, self.px(30))
            if photo:
                tk.Label(cell, image=photo, bg=C["panel"]).pack()
            tk.Label(cell, text=champ, fg=C["gold"], bg=C["panel"], font=self.f["small"]).pack()
        tk.Label(grid, text="Best pick", fg=C["muted"], bg=C["panel"], font=self.f["small"]).grid(
            row=0, column=4 + len(mine), sticky="w", padx=(self.px(16), 0))

        rows = []
        for enemy in enemies:
            widgets = []
            icon = tk.Label(grid, bg=C["panel"])
            name = tk.Label(grid, text=enemy, bg=C["panel"], font=self.f["h2"], anchor="w")
            widgets += [(icon, 0, {}), (name, 1, {"sticky": "w"})]
            cells = []  # (label, matchup)
            best = None
            for j, champ in enumerate(mine):
                m = lookup.get((champ, enemy))
                if m:
                    lbl = self._rating_badge(grid, m.rating, f"{m.rating}  {m.win_rate:.1f}%", width=11)
                    self._make_filter_click(lbl, m.rating)
                    cells.append((lbl, m))
                    if best is None or m.win_rate > best.win_rate:
                        best = m
                else:
                    lbl = tk.Label(grid, text="—" if champ == enemy else "N/A", bg=C["card"], fg=C["muted"],
                                   font=self.f["cell"], width=11)
                widgets.append((lbl, 3 + j, {"ipady": self.px(4)}))
            best_parts = None
            if best:
                bf = tk.Frame(grid, bg=C["panel"])
                b_icon = tk.Label(bf, bg=C["panel"])
                b_icon.pack(side="left")
                b_text = tk.Label(bf, text=f"{best.champ_playing}  {best.win_rate:.1f}%", bg=C["panel"], font=self.f["body"])
                b_text.pack(side="left", padx=self.px(6))
                widgets.append((bf, 4 + len(mine), {"sticky": "w", "padx": (self.px(16), 0)}))
                best_parts = (b_icon, b_text, best)

            def paint(enemy=enemy, icon=icon, name=name, cells=cells, best_parts=best_parts):
                row_on = any(self._shown(m.rating) for _l, m in cells) if self.rating_filter else True
                photo = self.icons.get(enemy, self.px(28), grey=not row_on)
                if photo:
                    icon.configure(image=photo)
                name.configure(fg=C["text"] if row_on else C["line"])
                for lbl, m in cells:
                    fill, font = GRADES[m.rating]
                    on = self._shown(m.rating)
                    lbl.configure(bg=f"#{fill}" if on else C["card"], fg=f"#{font}" if on else C["line"])
                if best_parts:
                    b_icon, b_text, best = best_parts
                    photo = self.icons.get(best.champ_playing, self.px(24), grey=not row_on)
                    if photo:
                        b_icon.configure(image=photo)
                    b_text.configure(fg=C["text"] if row_on else C["line"])

            self.filter_painters.append(paint)
            paint()
            rows.append((enemy, widgets))

        def layout(*_):
            q = champion_slug(filt.get())
            r = 1
            for enemy, widgets in rows:
                show = not q or q in champion_slug(enemy)
                for w, col, extra in widgets:
                    if show:
                        w.grid(row=r, column=col, **{**pad, **extra})
                    else:
                        w.grid_forget()
                r += 1 if show else 0
            scroll.to_top()

        filt.trace_add("write", layout)
        layout()
        if collect.get("failures"):
            tk.Label(page, text=f"{len(collect['failures'])} matchup(s) have no games on u.gg (N/A).",
                     fg=C["yellow"], bg=C["bg"], font=self.f["body"]).pack(anchor="w", pady=(self.px(6), 0))


def main() -> int:
    from_windows = "--tray" in sys.argv[1:]  # started by Windows: straight to the tray
    if not single.claim(quiet=from_windows):
        return 0  # already open: its window is in front now
    # A windowed .exe has no console: give print() somewhere harmless to go.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.platform == "win32":
        try:  # sharp text on high-DPI screens
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        try:  # own taskbar entry + icon instead of Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MrVaxiZ.LoLMatchupChecker")  # (the former name: it's what pinned icons go by)
        except Exception:
            pass
    root = tk.Tk()
    hidden = from_windows and bool(Settings().data.get("tray"))
    if hidden:
        root.withdraw()
    App(root, hidden)
    root.mainloop()
    single.release()  # downloads in the background may take a moment to stop: don't block a new start
    return 0


if __name__ == "__main__":
    sys.exit(main())
