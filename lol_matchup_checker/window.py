"""Remembers where the window was: monitor, position, size and whether it was maximized.

`place()` decides where a saved window goes, given the monitors that are connected now. If the
monitor it was on is gone, or the title bar would be out of reach, the window moves to a place
where you can see it.
"""

from __future__ import annotations

import re
import sys
import tkinter as tk
from collections.abc import Callable

Rect = tuple[int, int, int, int]  # left, top, right, bottom

TITLE_BAR = 40  # height of the strip you need to be able to grab
GRAB = 120  # and how much of its width has to be on a monitor
SAVE_DELAY_MS = 600
WINDOW_TAG = "PeelWindow"  # see bind_window

_GEOMETRY = re.compile(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$")


def parse_geometry(text: str) -> tuple[int, int, int, int] | None:
    """Tk's "1180x800+-1900+40" -> (x, y, width, height)."""
    m = _GEOMETRY.match(text)
    return (int(m[3]), int(m[4]), int(m[1]), int(m[2])) if m else None


def _overlap(a: Rect, b: Rect) -> int:
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def place(saved: dict, monitors: list[Rect]) -> tuple[int, int, int, int] | None:
    """Where to put the window: (x, y, width, height), or None to use the default place.

    Kept exactly as it was if its title bar can be reached; otherwise moved fully onto the monitor
    it's mostly on. None if that monitor isn't connected anymore."""
    try:
        x, y, w, h = (int(saved[k]) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        return None
    if w < 200 or h < 200 or not monitors:
        return None
    window = (x, y, x + w, y + h)
    home = max(monitors, key=lambda m: _overlap(window, m))
    if not _overlap(window, home):
        return None
    for left, top, right, bottom in monitors:
        reachable = min(x + w, right) - max(x, left)
        if reachable >= min(GRAB, w) and top - 12 <= y <= bottom - TITLE_BAR:  # -12: Windows' invisible border
            return x, y, w, h
    left, top, right, bottom = home
    w, h = min(w, right - left), min(h, bottom - top)
    return min(max(x, left), right - w), min(max(y, top), bottom - h), w, h


def fit(x: int, y: int, size: tuple[int, int], near: Rect, screens: list[Rect], edge: int = 8) -> tuple[int, int]:
    """Where a small window that should be at (x, y) goes, so all of it is on the monitor `near` is on. (Monitors to the
    left of the main one, or above it, have negative coordinates.)"""
    middle = ((near[0] + near[2]) // 2, (near[1] + near[3]) // 2)
    point = (*middle, middle[0] + 1, middle[1] + 1)
    left, top, right, bottom = max(screens, key=lambda m: (_overlap(point, m), _overlap(near, m)))
    return max(left + edge, min(x, right - size[0] - edge)), max(top + edge, min(y, bottom - size[1] - edge))


def spot_below(near: Rect, size: tuple[int, int], screens: list[Rect], gap: int, x: int | None = None) -> tuple[int, int]:
    """Right below something, or right above it if there's no room below."""
    x = near[0] if x is None else x
    below = fit(x, near[3] + gap, size, near, screens)
    return below if below[1] >= near[3] + gap else fit(x, near[1] - gap - size[1], size, near, screens)


def on_screen(widget: tk.Misc) -> Rect:
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    return x, y, x + widget.winfo_width(), y + widget.winfo_height()


def monitors(root: tk.Misc) -> list[Rect]:
    """Every connected monitor, without the taskbar. Elsewhere than on Windows: the whole desktop."""
    if sys.platform == "win32":
        try:
            found = _windows_monitors()
            if found:
                return found
        except Exception:  # noqa: BLE001 - never let this stop the app from starting
            pass
    x, y = root.winfo_vrootx(), root.winfo_vrooty()
    return [(x, y, x + root.winfo_vrootwidth(), y + root.winfo_vrootheight())]


def _windows_monitors() -> list[Rect]:
    import ctypes
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    user32 = ctypes.WinDLL("user32")  # own copy: setting argtypes on ctypes.windll would affect other code
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                  wintypes.LPARAM)
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), callback, wintypes.LPARAM]
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MonitorInfo)]
    out: list[Rect] = []

    def each(handle, _dc, _rect, _param):
        info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            r = info.rcWork
            out.append((r.left, r.top, r.right, r.bottom))
        return True

    user32.EnumDisplayMonitors(None, None, callback(each), 0)
    return out


def bind_window(root: tk.Tk, event: str, handler: Callable) -> None:
    """For events of the window itself. With root.bind() they'd also come from every single thing in it: more than a
    thousand calls whenever a page opens."""
    if WINDOW_TAG not in root.bindtags():
        root.bindtags((WINDOW_TAG, *root.bindtags()))
    root.bind_class(WINDOW_TAG, event, handler, add="+")


class WindowMemory:
    """Puts the window back where it was and saves its place whenever it's moved or resized."""

    def __init__(self, root: tk.Tk, saved: dict | None, save: Callable[[dict], None]):
        self.root, self._save = root, save
        self.place = dict(saved) if isinstance(saved, dict) else {}
        self._job: str | None = None
        self.maximize_later = False

    def restore(self, default_size: tuple[int, int], min_size: tuple[int, int]) -> None:
        spot = place(self.place, monitors(self.root)) if self.place else None
        if spot is None:
            self.root.geometry(f"{default_size[0]}x{default_size[1]}")
        else:
            x, y, w, h = spot
            self.root.geometry(f"{max(w, min_size[0])}x{max(h, min_size[1])}+{x}+{y}")
            self.maximize_later = bool(self.place.get("maximized"))
            if self.root.state() != "withdrawn":
                self.shown()
        bind_window(self.root, "<Configure>", self._moved)

    def shown(self) -> None:
        """The window is on the screen now (it may have started hidden in the tray)."""
        if self.maximize_later:
            self.maximize_later = False
            self._maximize()

    def _maximize(self) -> None:
        self.root.update_idletasks()  # the window must exist first, or Windows only half-maximizes it
        try:
            self.root.state("zoomed")  # maximizes on the monitor the window is on
        except tk.TclError:  # Linux spells it differently
            try:
                self.root.attributes("-zoomed", True)
            except tk.TclError:
                pass

    def _moved(self, _event=None) -> None:
        if self._job:
            self.root.after_cancel(self._job)
        self._job = self.root.after(SAVE_DELAY_MS, self.remember)  # once you stop dragging

    def remember(self) -> None:
        """Save the window's place now (skipped while it's minimized)."""
        if self._job:
            self.root.after_cancel(self._job)
            self._job = None
        try:
            state = self.root.state()
            spot = parse_geometry(self.root.geometry())
        except tk.TclError:
            return
        if state not in ("normal", "zoomed") or not spot:
            return
        new = dict(self.place)
        if state == "zoomed":
            new["maximized"] = True  # and where it really is now: geometry() can still say the size before
            self._follow_monitor(new, (self.root.winfo_rootx(), self.root.winfo_rooty(),
                                       self.root.winfo_width(), self.root.winfo_height()))
        else:
            new.update(zip(("x", "y", "w", "h"), spot), maximized=False)
        if new != self.place:
            self.place = new
            self._save(new)

    def _follow_monitor(self, new: dict, spot: tuple[int, int, int, int]) -> None:
        """Maximized: keep the normal size for later, but make sure it's on the monitor we're on now."""
        x, y, w, h = spot
        screens = monitors(self.root)
        here = max(screens, key=lambda m: _overlap((x, y, x + w, y + h), m))
        try:
            old = (new["x"], new["y"], new["x"] + new["w"], new["y"] + new["h"])
            if max(screens, key=lambda m: _overlap(old, m)) == here and _overlap(old, here):
                return
            w, h = new["w"], new["h"]
        except KeyError:
            w, h = round((here[2] - here[0]) * 0.7), round((here[3] - here[1]) * 0.8)
        w, h = min(w, here[2] - here[0]), min(h, here[3] - here[1])
        new.update(x=here[0] + (here[2] - here[0] - w) // 2, y=here[1] + (here[3] - here[1] - h) // 2, w=w, h=h)
