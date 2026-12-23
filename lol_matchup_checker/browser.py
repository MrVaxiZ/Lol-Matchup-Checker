"""Makes sure the browser Scrapling drives is installed, downloading it on first use.

With pip, `scrapling install` does this. The .exe can't run that, so if the browser is missing
the app downloads it itself (one time, ~150 MB, into %LOCALAPPDATA%\\ms-playwright).

The .exe doesn't contain patchright's driver (Node.js, 107 MB) either: a one-file exe unpacks
everything it contains on every start, and this is only needed for the browser fallback. If the
fallback is ever used, `ensure_driver` downloads the driver once, from the same patchright package on
PyPI that the exe was built with, and checks it against PyPI's checksum.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path

def default_browsers_dir() -> Path:
    """Where Playwright-style browsers normally live, shared with `scrapling install`."""
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "ms-playwright"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ms-playwright"


def use_shared_browser_folder() -> Path:
    """Inside the .exe, patchright would look for the browser in the app's temporary unpack folder
    (PLAYWRIGHT_BROWSERS_PATH=0), which a one-file exe deletes on exit: the browser would be
    downloaded again on every launch. Point it at the normal shared folder instead."""
    if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ and getattr(sys, "frozen", False):
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(default_browsers_dir())
    path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    return Path(path) if path and path != "0" else default_browsers_dir()


# ------------------------------------------------------------------ patchright's driver

def driver_version() -> str:
    from patchright._repo_version import version

    return version


def _node_name() -> str:
    return "node.exe" if sys.platform == "win32" else "node"


def _is_driver(folder: Path) -> bool:
    return (folder / _node_name()).is_file() and (folder / "package" / "cli.js").is_file()


def find_driver() -> Path | None:
    """The driver folder: patchright's own (installed with pip), or the one downloaded earlier."""
    import patchright

    from .cache import app_data_dir

    for folder in (Path(patchright.__file__).parent / "driver", app_data_dir() / f"browser-driver-{driver_version()}"):
        if _is_driver(folder):
            return folder
    return None


def _use_driver(folder: Path) -> None:
    """Make patchright start the driver in `folder`."""
    from patchright._impl import _driver, _transport

    command = (str(folder / _node_name()), str(folder / "package" / "cli.js"))
    _driver.compute_driver_executable = _transport.compute_driver_executable = lambda: command


def driver_download() -> dict:
    """PyPI's entry (url, size, sha256) for the patchright package that holds the driver for this system."""
    import urllib.request

    url = f"https://pypi.org/pypi/patchright/{driver_version()}/json"
    with urllib.request.urlopen(url, timeout=30) as resp:  # noqa: S310 (fixed https host)
        files = json.loads(resp.read())["urls"]
    system = {"win32": "win_amd64", "darwin": "macosx"}.get(sys.platform, "manylinux1_x86_64")
    for f in files:
        if f["filename"].endswith(".whl") and system in f["filename"]:
            return {"url": f["url"], "size": int(f["size"]), "sha256": f["digests"]["sha256"]}
    raise RuntimeError(f"PyPI has no patchright {driver_version()} for {system}")


def ensure_driver(log: Callable[[str], None] = print) -> Path:
    """Find patchright's driver, downloading it if this is the .exe and it's not there yet."""
    folder = find_driver()
    if folder is None:
        folder = _download_driver(log)
    _use_driver(folder)
    return folder


def _download_driver(log: Callable[[str], None]) -> Path:
    import urllib.request

    from .cache import app_data_dir

    info = driver_download()
    log(f"First use of the browser: downloading its driver (one time, {info['size'] / 1e6:.0f} MB). Please wait...")
    target = app_data_dir() / f"browser-driver-{driver_version()}"
    with tempfile.TemporaryDirectory(dir=app_data_dir(), prefix="driver-") as tmp:
        wheel, digest = Path(tmp) / "patchright.whl", hashlib.sha256()
        with urllib.request.urlopen(info["url"], timeout=60) as resp, wheel.open("wb") as out:  # noqa: S310
            while chunk := resp.read(1 << 20):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != info["sha256"]:
            raise RuntimeError("The browser driver was damaged while downloading (wrong checksum). Please try again.")
        prefix, unpacked = "patchright/driver/", Path(tmp) / "unpacked"
        with zipfile.ZipFile(wheel) as z:
            z.extractall(unpacked, [n for n in z.namelist() if n.startswith(prefix)])
        folder = unpacked / prefix
        if not _is_driver(folder):
            raise RuntimeError("The downloaded browser driver is incomplete.")
        if sys.platform != "win32":
            (folder / _node_name()).chmod(0o755)
        for old in app_data_dir().glob("browser-driver-*"):  # from earlier versions of the app
            shutil.rmtree(old, ignore_errors=True)
        folder.replace(target)
    log("Browser driver ready.")
    return target


def _driver_command() -> list[str]:
    ensure_driver()
    from patchright._impl._driver import compute_driver_executable

    driver = compute_driver_executable()
    return [str(part) for part in (driver if isinstance(driver, (tuple, list)) else (driver,))]


def _run_driver(args: list[str], **kwargs) -> subprocess.Popen:
    from patchright._impl._driver import get_driver_env

    use_shared_browser_folder()
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0  # no console window popping up
    return subprocess.Popen([*_driver_command(), *args], env=get_driver_env(), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                            creationflags=flags, **kwargs)


def browser_installed() -> bool:
    """True if the exact Chromium build this version of patchright needs is downloaded."""
    proc = _run_driver(["install", "--dry-run", "chromium"])
    out, _ = proc.communicate(timeout=60)
    locations = re.findall(r"Install location:\s*(.+)", out)
    return bool(locations) and Path(locations[0].strip()).is_dir()


_ANSI = re.compile(r"\x1b\[[0-9;]*m")


MISSING_HINTS = ("Executable doesn't exist", "playwright install", "patchright install", "browserType.launch")


def looks_like_missing_browser(exc: BaseException) -> bool:
    text = str(exc)
    return any(hint in text for hint in MISSING_HINTS[:3]) or (
        MISSING_HINTS[3] in text and "doesn't exist" in text.lower()
    )


def install_browser(log: Callable[[str], None] = print) -> None:
    """Download Chromium for patchright (the browser library Scrapling's stealth mode uses)."""
    log("First run: downloading the browser this app uses (one time, about 150 MB). Please wait...")
    proc = _run_driver(["install", "chromium"])
    assert proc.stdout is not None
    last_error = ""
    for raw in proc.stdout:
        line = _ANSI.sub("", raw).strip()
        if not line or line.startswith("at "):  # skip blank lines and Node stack traces
            continue
        if line.startswith("Error"):
            last_error = line
        log(f"  {line}")
    if proc.wait() != 0:
        hint = f" ({last_error})" if last_error else ""
        raise RuntimeError(f"Downloading the browser failed{hint}. Check your internet connection and try again.")
    log("Browser installed.")
