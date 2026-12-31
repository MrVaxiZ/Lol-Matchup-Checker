"""Waiting in the tray (next to the clock), and starting together with Windows.

With the option on, closing the window only hides it: the app keeps following the League client and
opens by itself when champ select starts. The .exe is then also started by Windows with `--tray`,
which means: straight to the tray, no window.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"  # HKEY_CURRENT_USER: this Windows user only
NAME = "Peel"
RUN_NAME = "LoL Matchup Checker"  # the entry in Windows' list: the former name, or a switched-off autostart would come back on
FLAG = "--tray"


class Tray:
    """The icon. The callbacks are called from its own thread."""

    def __init__(self, icon_file: Path, on_open: Callable[[], None], on_quit: Callable[[], None]):
        import pystray
        from PIL import Image

        with Image.open(icon_file) as picture:
            image = picture.convert("RGBA").resize((64, 64))
        menu = pystray.Menu(pystray.MenuItem("Open", lambda: on_open(), default=True),  # default: a click on the icon
                            pystray.MenuItem("Quit", lambda: on_quit()))
        self.icon = pystray.Icon("lol-matchup-checker", image, NAME, menu)
        self.icon.run_detached()

    def tell(self, text: str) -> None:
        try:
            self.icon.notify(text, NAME)
        except Exception:  # noqa: BLE001 - notifications can be switched off
            pass

    def stop(self) -> None:
        try:
            self.icon.stop()
        except Exception:  # noqa: BLE001
            pass


# ------------------------------------------------------------------ start with Windows (.exe only)

def can_autostart() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def _command() -> str:
    return f'"{sys.executable}" {FLAG}'


def autostart_command() -> str | None:
    """What Windows starts now, or None if the app isn't on the list."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return str(winreg.QueryValueEx(key, RUN_NAME)[0])
    except OSError:
        return None


def set_autostart(on: bool) -> None:
    if not can_autostart():
        return
    import winreg

    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if on:
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, _command())
            else:
                winreg.DeleteValue(key, RUN_NAME)
    except OSError:
        pass


def follow_moved_exe() -> None:
    """The .exe was moved or renamed: point Windows at the new place. Doesn't add it back if it was removed."""
    if can_autostart() and autostart_command() not in (None, _command()):
        set_autostart(True)
