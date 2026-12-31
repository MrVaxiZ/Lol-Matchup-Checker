"""Zest on the front page. When the app starts she looks out from behind the logo, says hi and plays on her slide next to it.
Every other time the page opens she's somewhere else, doing something else, and does that until you leave.

Her pictures (assets/home-<what>.webp, drawn by packaging/make_zest_home.py) are read one at a time while she's moving, so
nothing ever waits for her, and she stops when nobody can see her.
"""

from __future__ import annotations

import io
import json
import random
import sys
import time
import tkinter as tk

from .gui import C, asset

EVERY_MS = 50
AFTER_START_MS, AFTER_PAGE_MS = 700, 80  # the window and the page come first
REST_S = (1.2, 2.2)  # before she climbs up the slide again
PLACES = {  # where -> what she does there. "left" and "right": the first and the last card
    "logo": ("slide",),
    "on left": ("rope", "hoop"), "on right": ("rope", "hoop"),  # she stands on the card
    "under left": ("rope", "hoop"), "under right": ("rope", "hoop"),  # below it, at the bottom of the window
    "top left": ("swing",), "top right": ("swing",),  # it hangs from the top of the window
}
SMALLEST = 0.75  # smaller than that isn't worth it: then she goes somewhere else
SOLE = 4  # what of a picture is shown below her feet: her shadow


class HomeZest:
    def __init__(self, app, logo: tk.Label, cards: list[tk.Frame], floor: tk.Widget):
        self.app, self.logo, self.cards, self.floor = app, logo, cards, floor
        self.label = tk.Label(app.screen, bd=0, highlightthickness=0, padx=0, pady=0, bg=C["bg"])
        self.zoom = logo.winfo_reqwidth() / 128  # her pictures are drawn for a logo of this size
        self.shapes: dict[str, list[int]] = {}
        self.place = self.act = ""
        self.to_do: list[str] = []  # the hello
        self.film = self.name = self.picture = None
        self.kept: list = []  # the pictures of a loop, once they've been read
        self.slides: list = []  # those on the slide are big: only the part that she and the slide take up
        self.fresh = False  # the first picture of something
        self.at, self.scale = 0, 1.0
        self.checking: str | None = None
        self.next: str | None = app.root.after(AFTER_PAGE_MS if app.said_hi else AFTER_START_MS, self.start)

    def start(self) -> None:
        self.next = None
        if not self._there():
            return
        try:
            self.shapes = json.loads(asset("home.json").read_text(encoding="utf-8"))
            self.app.screen.update_idletasks()  # now everything has its place
            if self.app.said_hi:
                self._pick()
            else:
                self.app.said_hi = True
                self.place, self.act = "logo", "slide"
                self.to_do = ["peek", "hi" if self.app.settings.data.get("met_zest") else "zest"]
                self.app.settings.put("met_zest", True)
            self.app.zest_was = self.place, self.act
        except Exception:  # noqa: BLE001 - she's decoration: never let her break anything
            self._give_up()
            return
        self._go_on()

    def wake(self) -> None:
        """The window is back on the screen."""
        if self.next is None and self.logo.winfo_exists():
            self._go_on() if self.shapes else self.start()

    def moved(self) -> None:
        """The window has another size: is there still room for her?"""
        if self.place not in ("", "logo") and self.checking is None:
            self.checking = self.app.root.after(100, self._check)

    def stop(self) -> None:
        for job in (self.next, self.checking):
            if job:
                self.app.root.after_cancel(job)
        self.next = self.checking = None
        self.label.destroy()
        self.film, self.picture, self.kept, self.slides = None, None, [], []

    # ---- where, and what

    def _pick(self) -> None:
        """Something else than the last time, somewhere else. (If the window is too small for that: next to the logo.)"""
        place, act = self.app.zest_was
        choice = [(p, a) for p, acts in PLACES.items() for a in acts if p != place and a != act and self._size(p, a) >= SMALLEST]
        self.place, self.act = random.choice(choice or [("logo", "slide")])

    def _size(self, place: str, act: str) -> float:
        """How big she can be there, compared with the logo."""
        if place == "logo":
            return 1.0
        _x, y, _w, h = self.shapes[act]
        card, screen = self._card(place), self.app.screen
        top = card.winfo_rooty() - screen.winfo_rooty()
        if place.startswith("under"):
            room, tall = self.floor.winfo_rooty() - card.winfo_rooty() - card.winfo_height(), SOLE - y
        else:
            room, tall = top, y + h if act == "swing" else SOLE - y
        return min(1.0, (room - 6) / (tall * self.zoom))

    def _card(self, place: str) -> tk.Frame:
        return self.cards[0 if place.endswith("left") else -1]

    def _check(self) -> None:
        self.checking = None
        if self.app.home_zest is not self or not self.shapes:
            return
        size = self._size(self.place, self.act)
        if size < SMALLEST:
            self._pick()
            self.app.zest_was = self.place, self.act
        if size != self.scale:
            self.film, self.at, self.kept, self.slides = None, 0, [], []
            if self.next:
                self.app.root.after_cancel(self.next)
            self._go_on()

    # ---- moving

    def _go_on(self) -> None:
        self.next = None
        if not self._there():
            return
        try:
            if self.film is None and not (self.at or self.kept and self.name == self.act):
                self._open(self.to_do.pop(0) if self.to_do else "sit" if self.name in ("slide", "hi", "zest") else self.act)
            wait = self._show()
        except Exception:  # noqa: BLE001
            self._give_up()
            return
        self.next = self.app.root.after(wait, self._go_on)

    def _open(self, name: str) -> None:
        from PIL import Image
        from PIL.WebPImagePlugin import WebPImageFile

        self.name, self.at, self.kept, self.fresh = name, 0, [], True
        if name != "slide" or not self.slides:
            self.film = WebPImageFile(io.BytesIO(asset(f"home-{name}.webp").read_bytes()))
        x, y, w, h = self.shapes[name]
        self.scale = self._size(self.place, name) if self.place != "logo" else 1.0
        zoom = self.zoom * self.scale
        self.size = max(1, round(w * zoom)), max(1, round(h * zoom))
        self.mirrored = self.place.endswith("left")  # her hair points away from the middle
        if self.mirrored:
            x = -x - w
        self.high = self.size[1]
        if self.place == "logo":
            self.behind = Image.new("RGB", self.size, C["bg"])
            icon = self._icon()
            self.behind.paste(icon, (-round(x * zoom), -round(y * zoom)), icon)
            self.spot = {"in_": self.logo, "relx": 0, "rely": 0, "x": round(x * zoom), "y": round(y * zoom)}
        else:
            card = self._card(self.place)
            middle = card.winfo_rootx() + card.winfo_width() // 2 - self.app.screen.winfo_rootx() - self.app.screen.winfo_width() // 2
            if name == "swing":
                self.spot = {"in_": self.app.screen, "relx": 0.5, "rely": 0, "x": middle + round(x * zoom), "y": round(y * zoom)}
            else:
                self.high = min(self.size[1], round((SOLE - y) * zoom))
                on = self.place.startswith("on")
                self.spot = {"in_": card if on else self.floor, "relx": 0.5, "rely": 0, "x": (0 if on else middle) + round(x * zoom), "y": -self.high}
            self.behind = Image.new("RGB", self.size, C["bg"])

    def _icon(self):
        """The logo with the same dots that tkinter shows (PhotoImage.subsample)."""
        from PIL import Image

        with Image.open(asset("icon.png")) as icon:
            size = self.logo.winfo_reqwidth()
            step = icon.width / size
            return icon.convert("RGBA").transform((size, size), Image.Transform.AFFINE, (step, 0, (1 - step) / 2, 0, step, (1 - step) / 2),
                                                  Image.Resampling.NEAREST)

    def _read(self):
        from PIL import Image, ImageTk

        self.film.seek(self.at)
        zest = self.film.convert("RGBA")
        if self.mirrored:
            zest = zest.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if zest.size != self.size:
            zest = zest.resize(self.size, Image.Resampling.BILINEAR if self.zoom < 1.5 else Image.Resampling.BICUBIC)
        flat = self.behind.copy()
        flat.paste(zest, (0, 0), zest)
        if self.name == "slide":
            box = zest.getbbox()
            self.slides.append((flat.crop(box), box))
        return ImageTk.PhotoImage(flat.crop((0, 0, self.size[0], self.high)), master=self.label)

    def _again(self):
        """A picture on the slide that has been read before."""
        from PIL import ImageTk

        part, box = self.slides[self.at]
        flat = self.behind.copy()
        flat.paste(part, box)
        return ImageTk.PhotoImage(flat, master=self.label)

    def _show(self) -> int:
        """The next picture. Returns how long it stays, in ms."""
        started = time.perf_counter()
        first, self.fresh = self.fresh, False
        if self.film is None:
            picture = self._again() if self.name == "slide" else self.kept[self.at]
        else:
            picture = self._read()
            if self.place != "logo":
                self.kept.append(picture)
        self.label.configure(image=picture)
        self.picture = picture  # (the one before may go now)
        if first:
            self.label.place(**self.spot, bordermode="outside")
            self.label.lift()
        self.at += 1
        if self.at == (self.film.n_frames if self.film else len(self.slides if self.name == "slide" else self.kept)):
            self.film, self.at = None, 0
        if first and self.name == "sit":
            return round(1000 * random.uniform(*REST_S))
        return max(5, EVERY_MS - round(1000 * (time.perf_counter() - started)))

    # ---- is it worth it?

    def _there(self) -> bool:
        return self.app.home_zest is self and bool(self.app.screen.winfo_viewable())

    def _give_up(self) -> None:
        self.app.root.report_callback_exception(*sys.exc_info())  # written down in errors.txt
        self.app.home_zest = None
        self.stop()
