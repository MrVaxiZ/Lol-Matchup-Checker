"""Starting fast, opening on the chosen screen, and putting the window back where it was."""

import json
import os
import queue
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("tkinter")

from lol_matchup_checker import gui, window  # noqa: E402

LEFT, MAIN = (-1920, 0, 0, 1040), (0, 0, 2560, 1400)  # second monitor on the left, main one with a taskbar


# ---------------------------------------------------------------- fast start

@pytest.mark.parametrize("module", ["gui", "live_gui"])
def test_window_doesnt_wait_for_heavy_libraries(module):
    """Each of these adds a noticeable delay before the window shows up; load them when they're needed."""
    code = f"import sys, lol_matchup_checker.{module}; print(' '.join(sys.modules))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         cwd=Path(__file__).parents[1]).stdout.split()
    assert not {"openpyxl", "PIL", "curl_cffi", "asyncio", "pystray"} & set(out)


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


def test_looking_again_only_finds_whats_new(tmp_path, monkeypatch):
    version, asked = "16.1.1", []

    def get(url, timeout=0):
        asked.append(url)
        if url.endswith("versions.json"):
            return json.dumps([version]).encode()
        return champion_json(*(("Ahri", "Newchamp") if version > "16.1.1" else ("Ahri",))) if url.endswith("champion.json") else b"i"

    catalog, _events = run_catalog(tmp_path, monkeypatch, get)
    asked.clear()
    catalog._load()
    assert len(asked) == 1 and catalog.events.empty()  # days later: nothing new
    version = "16.2.1"
    catalog._load()
    assert [catalog.events.get_nowait()[0] for _ in range(3)] == ["catalog", "icon", "icons_done"]


def test_leftovers_of_older_versions_are_deleted(tmp_path, monkeypatch):
    old = tmp_path / "champions_15.9.1.json"
    for path in (old, tmp_path / "champions_16.1.1.json"):
        path.write_bytes(champion_json("Ahri"))
    os.utime(old, (1, 1))
    (tmp_path / "matchup_cache.json").write_text("{}")
    (tmp_path / "browser-driver-1.2").mkdir()
    (tmp_path / "browser-driver-1.2" / "node.exe").write_text("x")
    run_catalog(tmp_path, monkeypatch, lambda url, timeout=0: b'["16.1.1"]' if "versions" in url else b"i")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["champions_16.1.1.json", "icons"]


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


def test_small_windows_open_on_the_apps_monitor():
    size, both = (300, 200), [MAIN, LEFT]  # the app is on the left monitor, League on the main one
    assert window.spot_below((-900, 400, -850, 420), size, both, 6) == (-900, 426)  # right below what you point at
    assert window.spot_below((-900, 400, -850, 420), size, both, 6, x=-890) == (-890, 426)
    assert window.spot_below((-900, 1000, -850, 1020), size, both, 6) == (-900, 794)  # no room below: right above
    assert window.spot_below((-100, 400, -50, 420), size, both, 6) == (-308, 426)  # not across onto the main one
    assert window.spot_below((700, 400, 750, 420), size, both, 6) == (700, 426)
    above = [(0, -1080, 1920, 0), (0, 0, 2560, 1400)]
    assert window.spot_below((700, -500, 750, -480), size, above, 6) == (700, -474)
    assert window.fit(-1500, 300, (700, 500), (-1900, 0, -720, 800), both) == (-1500, 300)
