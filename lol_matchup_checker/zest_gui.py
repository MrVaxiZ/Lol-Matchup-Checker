"""Zest, the orange with the long peel hair: she shows at a glance what's going on.

She sleeps until there's a champ select, looks at the picks with you, cheers, cries, and so on. While you play she keeps
still. On the other pages she searches, takes notes or runs along. (On the front page: zest_home.py.) Her pictures
(assets/zest-<mood>.webp, drawn by packaging/make_zest.py and make_zest_home.py) are read one at a time while she's moving,
so nothing ever waits for her, and she stops when nobody can see her. Whatever goes wrong with her: the app goes on without.
"""

from __future__ import annotations

import io
import sys
import time
import tkinter as tk
from collections.abc import Callable

from .gui import C, asset

EVERY_MS = 50
ONCE = {"far-ahead", "ready"}  # moves once, then keeps still: you're playing, or reading


class Zest:
    """One label that's put wherever there's room for her. `screen` knows where (zest_spot), whether it's still open
    (current), and what she has already done there once (done_once)."""

    def __init__(self, screen):
        self.screen, self.app, self.px = screen, screen.app, screen.px
        self.label = tk.Label(self.app.screen, bd=0, highlightthickness=0, bg=C["panel"])
        self.label.bind("<Map>", self.wake)
        self.mood = ""
        self.shown: tuple | None = None  # (mood, height, color behind her)
        self.where: tuple | None = None
        self.pictures: list = []
        self.before: list = []
        self.film = None  # where the pictures come from, until all have been read
        self.at = 0
        self.next: str | None = None
        self.looking: str | None = None
        self.broken = False

    # ---- what she does

    def feel(self, mood: str) -> None:
        self.mood = "" if self.broken else mood
        if not self.mood:
            self.hide()
        else:
            self.look_around()

    def look_around(self, _event=None) -> None:
        """Something moved: find her place again, once everything has settled."""
        if self.mood and self.looking is None:
            self.looking = self.app.root.after(15, self._settle)

    def hide(self) -> None:
        self._stop()
        self.label.place_forget()
        self.label.configure(image="")
        self.shown = self.where = self.film = None
        self.pictures, self.before = [], []

    def _give_up(self) -> None:
        self.broken = True
        self.app.root.report_callback_exception(*sys.exc_info())  # written down in errors.txt
        self.hide()

    def wake(self, _event=None) -> None:
        """She can be seen (again)."""
        if self.shown and self.pictures and self.next is None:
            self._step()

    # ---- where she is

    def _settle(self) -> None:
        self.looking = None
        if not self.mood or not self.label.winfo_exists() or not self.screen.current():
            return
        try:
            height, color, spot = self.screen.zest_spot(self.mood)
            if not height:
                self.hide()
                return
            if spot != self.where:
                self.where = spot
                self.label.place(**dict(spot))
                self.label.lift()
            if (self.mood, height, color) != self.shown:
                self._play(height, color)
        except Exception:  # noqa: BLE001 - she's decoration: never let her break anything
            self._give_up()

    # ---- her pictures

    def _play(self, height: int, color: str) -> None:
        from PIL.WebPImagePlugin import WebPImageFile

        self._stop()
        again = self.shown and self.shown[0] == self.mood  # only her place is a different one
        self.shown = self.mood, height, color
        self.before, self.pictures, self.at = self.pictures, [], 0  # (the old one stays up until there's a new one)
        self.film = WebPImageFile(io.BytesIO(asset(f"zest-{self.mood}.webp").read_bytes()))
        self.size = max(1, round(self.film.width * height / self.film.height)), height
        self.back = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
        self.label.configure(bg=color)
        if self.mood in ONCE and (again or self.mood in self.screen.done_once()):
            self._read(0)
            self.film = None
        self._step()

    def _read(self, n: int) -> None:
        from PIL import Image, ImageTk

        self.film.seek(n)
        picture = self.film.convert("RGBA")
        if picture.size != self.size:
            picture = picture.resize(self.size, Image.LANCZOS)
        flat = Image.new("RGB", self.size, self.back)
        flat.paste(picture, (0, 0), picture)
        self.pictures.append(ImageTk.PhotoImage(flat, master=self.label))

    def _step(self) -> None:
        self.next = None
        if not self.screen.current():
            return
        started = time.perf_counter()
        try:
            if self.film and self.at == len(self.pictures):
                self._read(self.at)
                if len(self.pictures) == self.film.n_frames:
                    self.film = None
            self.label.configure(image=self.pictures[self.at])
            self.before = []
            if self.film is None and len(self.pictures) == 1:
                return  # a still one
            if self.shown[0] in ONCE and self.film is None and self.at == len(self.pictures) - 1:
                self.screen.done_once().add(self.shown[0])
                self.label.configure(image=self.pictures[0])
                del self.pictures[1:]
                return
            if len(self.pictures) > 1 and not self.label.winfo_viewable():
                return  # nobody can see her: wake() goes on
        except Exception:  # noqa: BLE001
            self._give_up()
            return
        self.at = self.at + 1 if self.film or self.at + 1 < len(self.pictures) else 0
        spent = round(1000 * (time.perf_counter() - started))
        self.next = self.app.root.after(max(5, EVERY_MS - spent), self._step)

    def _stop(self) -> None:
        if self.next:
            self.app.root.after_cancel(self.next)
            self.next = None


class PageZest:
    """Zest on a page without a class of its own (gui.py). spot(mood) says where she goes: (height, color behind her,
    place options), or a height of 0 if there's no room."""

    def __init__(self, app, spot: Callable[[str], tuple[int, str, tuple]]):
        self.app, self.px, self.zest_spot = app, app.px, spot
        self._once: set[str] = set()
        self.zest = Zest(self)

    def current(self) -> bool:
        return self.app.page_zest is self

    def done_once(self) -> set[str]:
        return self._once
