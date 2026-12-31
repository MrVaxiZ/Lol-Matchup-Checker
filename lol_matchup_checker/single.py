"""Only one copy of the app at a time (Windows).

The running app holds a named mutex. A second copy sees it, brings the first one's window to the
front and closes. If that window is hidden in the tray, the second copy signals the first one (a named
event) to show it. If the first one doesn't answer (it's just closing, or it hangs), the second copy
starts normally: opening the app must never end with nothing on the screen.
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable

MUTEX = "Local\\MrVaxiZ.LoLMatchupChecker"  # Local: one per logged-in Windows user. (Still the former name, so older versions count too)
SHOW = "Local\\MrVaxiZ.LoLMatchupChecker.Show"
TITLE = "Peel"
FORMER_TITLE = "LoL Matchup Checker"  # what older versions are called
WAIT_S = 5.0  # for the first copy's window, when both were started at almost the same time

_ALREADY_EXISTS, _ACCESS_DENIED = 183, 5
_held = None


def claim(wait_s: float = WAIT_S, quiet: bool = False) -> bool:
    """True: this is the only copy, go on. False: another one is open (now in front), so close.
    quiet: started by Windows, straight to the tray: close without bringing the other one up."""
    if sys.platform != "win32":
        return True
    try:
        deadline, asked = time.monotonic() + wait_s, False
        while True:
            if _take():
                return True
            if quiet or _show_other():
                return False
            if not asked:
                _ask_to_show()
                asked = True
            if time.monotonic() > deadline:
                return True
            time.sleep(0.05)
    except Exception:  # noqa: BLE001 - never let this check stop the app from starting
        return True


def release() -> None:
    """Let another copy start: this one is closing, or handing over to a new version."""
    global _held
    if _held is not None:
        import ctypes

        ctypes.WinDLL("kernel32").CloseHandle(_held)
        _held = None


def listen(show: Callable[[], None]) -> None:
    """Call `show` (from a background thread) whenever a second copy asks for the window."""
    if sys.platform != "win32":
        return

    def wait() -> None:
        try:
            kernel32, event = _event()
            while kernel32.WaitForSingleObject(event, 0xFFFFFFFF) == 0:
                show()
        except Exception:  # noqa: BLE001 - a second copy then just starts normally
            pass

    threading.Thread(target=wait, daemon=True, name="second-copy").start()


def _event():
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateEventW(None, False, False, SHOW)  # opens it if it exists; resets itself
    if not handle:
        raise OSError(ctypes.get_last_error(), "CreateEvent failed")
    return kernel32, wintypes.HANDLE(handle)


def _ask_to_show() -> None:
    kernel32, event = _event()
    kernel32.SetEvent(event)
    kernel32.CloseHandle(event)


def _take() -> bool:
    global _held
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    ctypes.set_last_error(0)
    handle, error = kernel32.CreateMutexW(None, False, MUTEX), ctypes.get_last_error()
    if not handle:
        if error == _ACCESS_DENIED:  # the other copy runs as administrator
            return False
        raise OSError(error, "CreateMutex failed")
    handle = wintypes.HANDLE(handle)
    if error == _ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return False
    _held = handle
    return True


def _show_other() -> bool:
    """Bring the other copy's window to the front. False if it has no visible window."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    for name in ("IsWindowVisible", "IsIconic", "SetForegroundWindow"):
        getattr(user32, name).argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]

    window = next((w for title in (TITLE, FORMER_TITLE) if (w := user32.FindWindowW("TkTopLevel", title))), None)  # the class, so a folder with this name doesn't count
    if not window or not user32.IsWindowVisible(window):
        return False
    if user32.IsIconic(window):
        user32.ShowWindow(window, 9)  # SW_RESTORE (goes back to maximized if it was)
    # Windows doesn't always let another program take the focus; "on top" for a moment always works.
    always_on_top = user32.GetWindowLongW(window, -20) & 0x8  # GWL_EXSTYLE, WS_EX_TOPMOST
    flags = 0x1 | 0x2 | 0x10  # keep size, keep position, don't activate
    user32.SetWindowPos(window, wintypes.HWND(-1), 0, 0, 0, 0, flags)
    if not always_on_top:
        user32.SetWindowPos(window, wintypes.HWND(-2), 0, 0, 0, 0, flags)
    user32.SetForegroundWindow(window)
    return True
