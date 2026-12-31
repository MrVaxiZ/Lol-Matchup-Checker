"""Finds a newer release on GitHub and replaces the running .exe with it.

Windows doesn't let a running program be overwritten, but it can be renamed. So: download the new
.exe next to the current one, check it against the checksum GitHub publishes, rename the running one
to "<name>.exe.old", give the new one its name, start it, close. The next start deletes the old file.
If anything goes wrong before the last step, the current .exe stays exactly as it was.

Other PCs aren't as friendly as they could be: a virus scanner or OneDrive may hold a new file for a few seconds, and
downloads break off. So both are tried more than once.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

REPOS = ("MrVaxiZ/Lol-Matchup-Checker", "MrVaxiZ/Lol-Matchup-Checker_v2")  # current name, then the earlier one
API = "https://api.github.com/repos/{}/releases/latest"
DOWNLOADS = "https://github.com/MrVaxiZ/"  # never download the app from anywhere else
ASSETS = ("Peel.exe", "LoL-Matchup-Checker.exe")  # the same file twice: versions before the new name only know the second one
TRIES, PAUSE_S = 3, 2.0  # downloads
LOCKED_S = 20.0  # how long to wait for a file that another program holds


@dataclass(frozen=True)
class Release:
    version: str
    page: str
    download: str
    size: int
    sha256: str


class UpdateError(Exception):
    """The message is shown to the user."""


class Cancelled(Exception):
    pass


def parse_version(text: str) -> tuple[int, ...] | None:
    m = re.fullmatch(r"v?(\d+(?:\.\d+)*)", str(text).strip())
    return tuple(int(x) for x in m[1].split(".")) if m else None


def is_newer(version: str, than: str) -> bool:
    a, b = parse_version(version), parse_version(than)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def can_replace_itself() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def _open(url: str, timeout: float):
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "lol-matchup-checker", "Accept": "*/*"})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 (https URLs checked by the callers)


def read_release(data: dict) -> Release | None:
    """GitHub's answer -> what we need, or None if there's nothing usable (e.g. the .exe isn't uploaded yet)."""
    version = str(data.get("tag_name", "")).lstrip("v")
    if data.get("draft") or data.get("prerelease") or not parse_version(version):
        return None
    for asset in sorted(data.get("assets") or [], key=lambda a: a.get("name") != ASSETS[0]):
        kind, _, sha256 = str(asset.get("digest") or "").partition(":")
        url = str(asset.get("browser_download_url", ""))
        if asset.get("name") in ASSETS and kind == "sha256" and sha256 and url.startswith(DOWNLOADS):
            return Release(version, str(data.get("html_url", "")), url, int(asset.get("size") or 0), sha256.lower())
    return None


def find_update(current: str) -> Release | None:
    """The newest release if it's newer than `current`. Raises OSError / ValueError if GitHub can't be asked."""
    import urllib.error

    for repo in REPOS:
        try:
            with _open(API.format(repo), 15) as resp:
                release = read_release(json.loads(resp.read()))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                continue
            raise
        return release if release and is_newer(release.version, current) else None
    return None


def download(release: Release, exe: Path, progress: Callable[[int, int], None] = lambda done, total: None,
             cancelled: Callable[[], bool] = lambda: False) -> Path:
    """Download the new .exe next to the current one and check it. Returns its path ("<name>.exe.new")."""
    new = exe.with_name(exe.name + ".new")
    try:
        new.open("wb").close()
    except OSError as exc:  # (Windows' ransomware protection says "file not found")
        raise UpdateError(f"Windows doesn't let the app write to its folder ({exe.parent}). Move the app to another folder, "
                          "or download the new version by hand.") from exc
    for left in reversed(range(TRIES)):
        try:
            return _download(release, new, progress, cancelled)
        except UpdateError:
            if not left:
                raise
        time.sleep(PAUSE_S)
    raise AssertionError


def _download(release: Release, new: Path, progress: Callable[[int, int], None], cancelled: Callable[[], bool]) -> Path:
    import http.client

    digest, done = hashlib.sha256(), 0
    try:
        with new.open("wb") as out, _open(release.download, 60) as resp:
            while chunk := resp.read(1 << 18):
                if cancelled():
                    raise Cancelled
                digest.update(chunk)
                out.write(chunk)
                done += len(chunk)
                progress(done, release.size)
        if digest.hexdigest() != release.sha256:
            raise UpdateError("The download was damaged or incomplete, so it wasn't installed.")
        with new.open("rb") as f:
            if f.read(2) != b"MZ":
                raise UpdateError("The downloaded file isn't a Windows program, so it wasn't installed.")
    except BaseException as exc:
        _delete(new)
        if isinstance(exc, (OSError, http.client.HTTPException)):
            raise UpdateError(f"The download failed ({exc}).") from exc
        raise
    return new


def _move(what: Path, to: Path, wait_s: float) -> None:
    """Rename a file, also if another program (a virus scanner, OneDrive) holds it for a moment."""
    deadline = time.monotonic() + wait_s
    while True:
        try:
            return os.replace(what, to)
        except PermissionError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.25)


def install(new: Path, exe: Path, wait_s: float = LOCKED_S) -> None:
    """Swap the files. The running .exe keeps running from its renamed file. May take a while: not for the window's thread."""
    _load_what_is_needed_later()
    old = exe.with_name(exe.name + ".old")
    if not _delete(old):  # still in use: a copy from before the previous update is open
        old = exe.with_name(f"{exe.name}.old{int(time.time())}")
    try:
        _move(exe, old, wait_s)
        try:
            _move(new, exe, wait_s)
        except OSError:
            _move(old, exe, wait_s)  # put the current one back
            raise
    except OSError as exc:
        _delete(new)
        if isinstance(exc, PermissionError):
            raise UpdateError("Another program, probably your virus scanner, holds the app's file. Try again later, or download "
                              f"the new version by hand. ({exc})") from exc
        raise UpdateError(f"Couldn't replace the app's file ({exc}).") from exc


def _load_what_is_needed_later() -> None:
    """The app reads its own code from its .exe, when it's needed for the first time. Once the .exe is the new version,
    nothing can be read from it any more ("incorrect header check"). So load it before."""
    import contextlib
    import importlib
    import pkgutil

    for name in ("subprocess", "ctypes", "webbrowser", "traceback", "linecache", *(
            f"{__package__}.{m.name}" for m in pkgutil.iter_modules(sys.modules[__package__].__path__) if m.name != "__main__")):
        with contextlib.suppress(Exception):
            importlib.import_module(name)


def start(exe: Path) -> None:
    """Start the new version as a fresh program (not as a part of this one)."""
    import subprocess

    env = {k: v for k, v in os.environ.items() if k not in ("TCL_LIBRARY", "TK_LIBRARY")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # unpack again instead of using this version's files
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.SetDllDirectoryW(None)  # PyInstaller points it at this version's files
    subprocess.Popen([str(exe)], env=env, cwd=str(exe.parent), close_fds=True)


def _delete(path: Path) -> bool:
    try:
        path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def discard(exe: Path) -> None:
    """Delete a downloaded version that won't be installed."""
    _delete(exe.with_name(exe.name + ".new"))


def clean_up(exe: Path, wait_s: float = 20.0) -> None:
    """Delete what the last update left behind. The old version may need a moment to close first."""
    deadline = time.monotonic() + wait_s
    while True:
        try:
            left = [p for p in exe.parent.iterdir() if p.name.startswith(exe.name + ".old")]
        except OSError:
            return
        if all([_delete(p) for p in left]) or time.monotonic() > deadline:
            return
        time.sleep(0.5)
