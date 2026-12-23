"""Starting fast, opening on the chosen screen, and putting the window back where it was."""

import hashlib
import io
import json
import queue
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("tkinter")

from lol_matchup_checker import browser, cache, gui, window  # noqa: E402

LEFT, MAIN = (-1920, 0, 0, 1040), (0, 0, 2560, 1400)  # second monitor on the left, main one with a taskbar


# ---------------------------------------------------------------- fast start

@pytest.mark.parametrize("module", ["gui", "live_gui"])
def test_window_doesnt_wait_for_heavy_libraries(module):
    """Each of these adds a noticeable delay before the window shows up; load them when they're needed."""
    code = f"import sys, lol_matchup_checker.{module}; print(' '.join(sys.modules))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         cwd=Path(__file__).parents[1]).stdout.split()
    assert not {"openpyxl", "PIL", "lxml", "scrapling", "patchright", "curl_cffi", "asyncio"} & set(out)


def champion_json(*names):
    return json.dumps({"data": {n: {"id": n, "name": n, "key": str(i)} for i, n in enumerate(names, 1)}}).encode()


def run_catalog(tmp_path, monkeypatch, get):
    monkeypatch.setattr(gui, "_cache_dir", lambda: tmp_path)
    monkeypatch.setattr(gui, "_get", get)
    events = queue.Queue()
    catalog = gui.ChampionCatalog(events)
    catalog._load()
    return catalog, [events.get_nowait() for _ in range(events.qsize())]


def test_saved_champions_come_before_the_internet(tmp_path, monkeypatch):
    (tmp_path / "champions_16.1.1.json").write_bytes(champion_json("Ahri", "Zed"))
    (tmp_path / "icons").mkdir()
    (tmp_path / "icons" / "Ahri.png").write_bytes(b"ahri")
    asked = []

    def get(url, timeout=0):
        asked.append(url)
        if url.endswith("versions.json"):
            return b'["16.2.1"]'
        return champion_json("Ahri", "Zed", "Newchamp") if url.endswith("champion.json") else b"icon"

    catalog, events = run_catalog(tmp_path, monkeypatch, get)
    kinds = [e[0] for e in events]
    assert kinds[:3] == ["catalog", "icon", "icons_done"] and events[1][1:] == ("Ahri", b"ahri")  # all from disk
    assert [c["name"] for c in events[0][1]] == ["Ahri", "Zed"]
    assert [c["name"] for c in events[3][1]] == ["Ahri", "Newchamp", "Zed"]  # then the newer list
    assert (catalog.version, catalog.checked) == ("16.2.1", True)
    assert sum("img" in u for u in asked) == 2  # Ahri's icon was on disk


def test_same_version_changes_nothing_and_offline_works(tmp_path, monkeypatch):
    (tmp_path / "champions_16.1.1.json").write_bytes(champion_json("Ahri"))
    _c, events = run_catalog(tmp_path, monkeypatch, lambda url, timeout=0: b'["16.1.1"]' if "versions" in url else b"i")
    assert [e[0] for e in events].count("catalog") == 1

    def offline(url, timeout=0):
        raise OSError("offline")

    catalog, events = run_catalog(tmp_path, monkeypatch, offline)
    assert events[0][0] == "catalog" and not catalog.checked
    (tmp_path / "champions_16.1.1.json").write_text("{broken")  # e.g. the PC was switched off while saving
    _c, events = run_catalog(tmp_path, monkeypatch, offline)
    assert [e[0] for e in events] == ["catalog_error"]


# ---------------------------------------------------------------- browser driver (left out of the .exe)

def fake_wheel(good=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("patchright/__init__.py", "")
        z.writestr(f"patchright/driver/{browser._node_name()}", "node")
        if good:
            z.writestr("patchright/driver/package/cli.js", "cli")
    return buf.getvalue()


@pytest.fixture
def no_driver(tmp_path, monkeypatch):
    patchright = pytest.importorskip("patchright")
    from patchright._impl import _driver, _transport
    monkeypatch.setattr(patchright, "__file__", str(tmp_path / "exe" / "patchright" / "__init__.py"))
    for module in (_driver, _transport):  # put back whatever ensure_driver changes
        monkeypatch.setattr(module, "compute_driver_executable", module.compute_driver_executable)
    monkeypatch.setattr(cache, "app_data_dir", lambda: tmp_path)

    def serve(wheel, sha=None):
        info = {"url": "https://files.example/w.whl", "size": len(wheel), "sha256": sha or hashlib.sha256(wheel).hexdigest()}
        monkeypatch.setattr(browser, "driver_download", lambda: info)
        monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=0: io.BytesIO(wheel))
    return serve


def test_driver_downloaded_once_then_reused(no_driver, tmp_path, monkeypatch):
    from patchright._impl import _transport
    (tmp_path / "browser-driver-0.0.1").mkdir()  # left by an older version of the app
    assert browser.find_driver() is None
    no_driver(fake_wheel())
    folder = browser.ensure_driver(lambda m: None)
    assert _transport.compute_driver_executable() == (str(folder / browser._node_name()), str(folder / "package" / "cli.js"))
    assert [p.name for p in tmp_path.glob("*driver*")] == [folder.name]
    monkeypatch.setattr(browser, "driver_download", lambda: pytest.fail("downloaded again"))
    assert browser.ensure_driver(lambda m: None) == folder
    monkeypatch.setattr(_transport, "compute_driver_executable", None)  # next start of the app, nothing set up yet
    assert browser._driver_command() == [str(folder / browser._node_name()), str(folder / "package" / "cli.js")]


@pytest.mark.parametrize("wheel,sha,message", [(fake_wheel(), "0" * 64, "checksum"), (fake_wheel(good=False), None, "incomplete")])
def test_bad_driver_download_is_refused(no_driver, wheel, sha, message):
    no_driver(wheel, sha)
    with pytest.raises(RuntimeError, match=message):
        browser.ensure_driver(lambda m: None)
    assert browser.find_driver() is None


# ---------------------------------------------------------------- where the window goes

def saved(x, y, w=1180, h=800):
    return {"x": x, "y": y, "w": w, "h": h}


@pytest.mark.parametrize("spot,screens,expected", [
    (saved(-1700, 60), [MAIN, LEFT], (-1700, 60, 1180, 800)),  # on the second monitor: back there, exactly
    (saved(-1700, 60), [MAIN], None),  # that monitor was unplugged: default place
    (saved(-600, 60), [MAIN, LEFT], (-600, 60, 1180, 800)),  # across both monitors: left alone
    (saved(-600, 60), [MAIN], (-600, 60, 1180, 800)),  # still grabbable by its right part
    (saved(-1100, 60), [MAIN], (0, 60, 1180, 800)),  # only a sliver visible: pulled in
    (saved(500, -300), [MAIN], (500, 0, 1180, 800)),  # title bar above the screen
    (saved(500, 1390), [MAIN], (500, 600, 1180, 800)),  # title bar behind the taskbar
    (saved(2500, 60, 3000, 2000), [MAIN], (0, 0, 2560, 1400)),  # bigger than the monitor
    (saved(-8, 0), [MAIN], (-8, 0, 1180, 800)),  # snapped left: Windows' invisible border
    ({}, [MAIN], None), ({"x": "a", "y": 0, "w": 1, "h": 1}, [MAIN], None), (saved(0, 0, 5, 5), [MAIN], None),
])
def test_place(spot, screens, expected):
    assert window.place(spot, screens) == expected


def test_parse_geometry():
    assert window.parse_geometry("1180x800+-1900+40") == (-1900, 40, 1180, 800)
    assert window.parse_geometry("nonsense") is None


def test_settings_keep_window_and_start_screen(tmp_path):
    s = gui.Settings(tmp_path / "settings.json")
    s.put("window", saved(1, 2))
    s.put("start_screen", "live")
    s.save(remember=False)
    again = gui.Settings(tmp_path / "settings.json").data
    assert again["window"] == saved(1, 2) and again["start_screen"] == "live"
