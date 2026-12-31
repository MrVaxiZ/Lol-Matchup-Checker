"""Finding, checking and installing a newer release, and when the pop-up may show."""

import hashlib
import io
import json
import types
import urllib.error

import pytest

pytest.importorskip("tkinter")

from lol_matchup_checker import update_gui, updater  # noqa: E402
from lol_matchup_checker.live_gui import LiveState  # noqa: E402

NEW_EXE = b"MZ" + b"new version" * 50_000


def github(version="2.1.6", exe=NEW_EXE, **asset):
    """What GitHub's API answers (same fields as for the real v2.1.5)."""
    base = f"https://github.com/MrVaxiZ/Lol-Matchup-Checker/releases/download/v{version}/{updater.ASSETS[0]}"
    return {"tag_name": f"v{version}", "draft": False, "prerelease": False,
            "html_url": f"https://github.com/MrVaxiZ/Lol-Matchup-Checker/releases/tag/v{version}",
            "assets": [{"name": updater.ASSETS[0], "size": len(exe), "state": "uploaded",
                        "digest": "sha256:" + hashlib.sha256(exe).hexdigest(), "browser_download_url": base, **asset}]}


@pytest.fixture
def web(monkeypatch):
    """web(answer) makes the updater get `answer` (bytes, dict or an exception) from the internet."""
    asked = []

    def serve(*answers):
        queue = list(answers)

        def open_(url, timeout):
            asked.append(url)
            answer = queue.pop(0) if len(queue) > 1 else queue[0]
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(json.dumps(answer).encode() if isinstance(answer, dict) else answer)
        monkeypatch.setattr(updater, "_open", open_)
        return asked
    return serve


@pytest.mark.parametrize("new,old,newer", [("2.1.6", "2.1.5", True), ("2.1.5", "2.1.5", False), ("2.1.4", "2.1.5", False),
                                           ("2.1.10", "2.1.9", True), ("3", "2.9.9", True), ("2.1", "2.1.0", False), ("beta", "2.1", False)])
def test_is_newer(new, old, newer):
    assert updater.is_newer(new, old) is newer


def test_find_update(web):
    asked = web(github())
    release = updater.find_update("2.1.5")
    assert release.version == "2.1.6" and release.size == len(NEW_EXE)
    assert updater.find_update("2.1.6") is None
    assert asked[0] == "https://api.github.com/repos/MrVaxiZ/Lol-Matchup-Checker/releases/latest"


def test_find_update_after_a_repo_rename(web):
    asked = web(urllib.error.HTTPError("u", 404, "Not Found", None, None), github())
    assert updater.find_update("2.1.5").version == "2.1.6" and len(asked) == 2


def test_the_file_with_the_new_name_comes_first():
    new = github()
    old = {**new["assets"][0], "name": "LoL-Matchup-Checker.exe", "browser_download_url": new["assets"][0]["browser_download_url"].replace("Peel", "LoL-Matchup-Checker")}
    both = {**new, "assets": [old, *new["assets"]]}
    assert updater.read_release(both).download.endswith("/Peel.exe")
    assert updater.read_release({**new, "assets": [old]}).download.endswith("/LoL-Matchup-Checker.exe")


@pytest.mark.parametrize("data", [
    {**github(), "assets": []},  # published, but the .exe isn't uploaded yet
    {**github(), "draft": True}, {**github(), "prerelease": True}, {**github(), "tag_name": "nightly"},
    github(digest=None),  # nothing to check the download against
    github(browser_download_url="https://evil.example/Peel.exe"), {},
])
def test_unusable_releases_are_ignored(data):
    assert updater.read_release(data) is None


@pytest.fixture
def exe(tmp_path):
    path = tmp_path / "Peel.exe"
    path.write_bytes(b"MZ old version")
    return path


@pytest.fixture(autouse=True)
def no_pauses(monkeypatch):
    monkeypatch.setattr(updater, "PAUSE_S", 0)


def names(exe):
    return sorted(p.name for p in exe.parent.iterdir())


def test_download_and_install(web, exe):
    web(NEW_EXE)
    seen = []
    new = updater.download(updater.read_release(github()), exe, lambda done, total: seen.append((done, total)))
    assert exe.read_bytes() == b"MZ old version" and seen[-1] == (len(NEW_EXE), len(NEW_EXE))
    updater.install(new, exe)
    assert exe.read_bytes() == NEW_EXE and names(exe) == [exe.name, exe.name + ".old"]
    updater.clean_up(exe, wait_s=0)
    assert names(exe) == [exe.name]


@pytest.mark.parametrize("content,error", [(NEW_EXE[:-1], updater.UpdateError), (OSError("connection lost"), updater.UpdateError)])
def test_bad_download_leaves_everything_as_it_was(web, exe, content, error):
    web(content)
    with pytest.raises(error):
        updater.download(updater.read_release(github()), exe)
    assert names(exe) == [exe.name] and exe.read_bytes() == b"MZ old version"


def test_cancel_and_not_a_program(web, exe):
    web(NEW_EXE)
    with pytest.raises(updater.Cancelled):
        updater.download(updater.read_release(github()), exe, cancelled=lambda: True)
    web(b"<html>")
    with pytest.raises(updater.UpdateError, match="Windows program"):
        updater.download(updater.read_release(github(exe=b"<html>")), exe)
    assert names(exe) == [exe.name]


@pytest.mark.parametrize("first", [NEW_EXE[:-1], OSError("connection lost"), OSError("timed out")])
def test_a_download_that_breaks_off_is_tried_again(web, exe, first):
    asked = web(first, first, NEW_EXE)
    new = updater.download(updater.read_release(github()), exe)
    assert len(asked) == 3 and new.read_bytes() == NEW_EXE


def test_a_folder_nobody_may_write_to(web, exe, monkeypatch):
    asked, real = web(NEW_EXE), type(exe).open

    def refuse(self, mode="r", *a, **kw):
        if "w" in mode:
            raise FileNotFoundError(2, "No such file or directory")  # what Windows' ransomware protection says
        return real(self, mode, *a, **kw)
    monkeypatch.setattr(type(exe), "open", refuse)
    with pytest.raises(updater.UpdateError, match="Move the app to another folder"):
        updater.download(updater.read_release(github()), exe)
    assert not asked  # not after 18 MB


def locked(monkeypatch, times):
    """The virus scanner holds the file for a moment."""
    real, left = updater.os.replace, [times]

    def replace(a, b):
        if left[0]:
            left[0] -= 1
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        real(a, b)
    monkeypatch.setattr(updater.os, "replace", replace)
    monkeypatch.setattr(updater.time, "sleep", lambda _s: None)


def test_a_locked_file_is_waited_for(exe, monkeypatch):
    new = exe.with_name(exe.name + ".new")
    new.write_bytes(NEW_EXE)
    locked(monkeypatch, 5)
    updater.install(new, exe)
    assert exe.read_bytes() == NEW_EXE


def test_a_file_that_stays_locked(exe, monkeypatch):
    new = exe.with_name(exe.name + ".new")
    new.write_bytes(NEW_EXE)
    locked(monkeypatch, 10**9)
    with pytest.raises(updater.UpdateError, match="virus scanner"):
        updater.install(new, exe, wait_s=0.01)
    assert names(exe) == [exe.name] and exe.read_bytes() == b"MZ old version"


def test_everything_is_loaded_before_the_swap(exe, monkeypatch):
    """Afterwards the app can't read its own code any more: it's in the .exe that was just replaced."""
    import sys
    new, loaded = exe.with_name(exe.name + ".new"), []
    new.write_bytes(NEW_EXE)
    for name in ("lol_matchup_checker.excel", "webbrowser"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setattr(updater, "_move", lambda *a: loaded.append({"lol_matchup_checker.excel", "webbrowser", "subprocess"} <= set(sys.modules)))
    updater.install(new, exe)
    assert loaded == [True, True]


def test_failed_swap_puts_the_old_one_back(exe):
    with pytest.raises(updater.UpdateError):
        updater.install(exe.with_name("missing.new"), exe)
    assert names(exe) == [exe.name] and exe.read_bytes() == b"MZ old version"


# ---------------------------------------------------------------- when the pop-up shows

class FakeApp:
    def __init__(self, skipped=None):
        self.waiting = []
        self.root = types.SimpleNamespace(after=lambda ms, fn: self.waiting.append(fn))
        self.running, self.hidden, self.live = False, False, types.SimpleNamespace(draft=None, phase="Lobby", game=None, over=False)
        self.live.playing = lambda: LiveState.playing(self.live)
        self.settings = types.SimpleNamespace(data={"skip_version": skipped}, put=lambda k, v: self.settings.data.update({k: v}))
        self.paint_update_link = lambda: None

    def tick(self):
        todo, self.waiting = self.waiting, []
        for fn in todo:
            fn()


@pytest.fixture
def updates(monkeypatch):
    log = []
    monkeypatch.setattr(update_gui.Updates, "_show_offer", lambda self: (setattr(self, "state", "offer"), log.append("offer")))
    monkeypatch.setattr(update_gui.Updates, "_hide", lambda self: log.append("hide"))
    monkeypatch.setattr(update_gui.Updates, "_finish", lambda self: log.append("restart"))

    def make(**kw):
        u = update_gui.Updates(FakeApp(**kw))
        u.app.waiting.clear()  # the check itself
        u.log = log
        return u
    return make


RELEASE = updater.read_release(github())


def test_skipped_version_isnt_offered_but_the_next_one_is(updates):
    u = updates()
    u.handle("found", RELEASE)
    assert u.log == ["offer"]
    u.skip()
    u = updates(skipped="2.1.6")
    u.log.clear()
    u.handle("found", RELEASE)
    assert u.log == []
    u.handle("found", updater.read_release(github("2.1.7")))
    assert u.log == ["offer"]


def test_never_during_champ_select(updates):
    u = updates()
    u.app.live.phase = "ChampSelect"
    u.handle("found", RELEASE)
    u.app.tick()
    assert u.log == []
    u.app.live.phase, u.app.hidden = "Lobby", True  # nor while waiting in the tray
    u.app.tick()
    assert u.log == []
    u.app.hidden = False
    u.app.tick()
    assert u.log == ["offer"]
    u.app.live.draft = object()  # champ select starts while it's open: it goes away, and comes back after
    u.app.tick()
    assert u.log == ["offer", "hide"]
    u.app.live.draft = None
    u.app.tick()
    assert u.log == ["offer", "hide", "offer"]


def test_no_restart_in_the_middle_of_champ_select(updates):
    u = updates()
    u.state, u.app.live.draft = "downloading", object()
    u.handle("downloaded", "new.exe")
    u.app.tick()
    assert "restart" not in u.log
    u.app.live.draft = None
    u.app.tick()
    assert u.log[-1] == "restart"


def test_installing_and_what_went_wrong(monkeypatch, exe, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    log = []
    monkeypatch.setattr(update_gui.Updates, "_hide", lambda self: None)
    monkeypatch.setattr(update_gui.Updates, "_show_installing", lambda self: log.append("installing"))
    monkeypatch.setattr(update_gui.Updates, "_restart", lambda self: log.append("restart"))
    monkeypatch.setattr(update_gui.Updates, "_error", lambda self, text: log.append(text))
    monkeypatch.setattr(update_gui.threading, "Thread", lambda target, daemon: types.SimpleNamespace(start=target))
    monkeypatch.setattr(updater, "LOCKED_S", 0)
    u = update_gui.Updates(FakeApp())
    u.app.events = types.SimpleNamespace(put=lambda e: u.handle(e[1], e[2]))
    u.release, u.exe, u.new, u.state = RELEASE, exe, exe.with_name(exe.name + ".new"), "ready"
    u.new.write_bytes(NEW_EXE)
    u._tick()
    assert log == ["installing", "restart"] and exe.read_bytes() == NEW_EXE
    u.state = "ready"  # and now there's no new file
    u._tick()
    assert "Couldn't replace" in log[-1] and u.state == "failed"
    written = (tmp_path / "data" / "lol-matchup-checker" / "errors.txt").read_text(encoding="utf-8")
    assert "to 2.1.6" in written and "Couldn't replace" in written


@pytest.mark.parametrize("phase", ["GameStart", "InProgress", "Reconnect"])
def test_never_during_a_game(updates, phase):
    u = updates()
    u.app.live.phase = phase
    u.handle("found", RELEASE)
    u.app.tick()
    assert u.log == [] and u.later() == "after your game"
    u.app.live.phase = "EndOfGame"
    u.app.tick()
    assert u.log == ["offer"]
    u.app.live.phase = phase  # a game starts while it's open
    u.app.tick()
    assert u.log == ["offer", "hide"]
    u.app.live.phase = "Lobby"
    u.app.tick()
    assert u.log == ["offer", "hide", "offer"] and u.later() == "after champ select"


def test_a_game_the_client_doesnt_know_about(updates):
    """The League client can crash while the game goes on."""
    u = updates()
    u.app.live.phase, u.app.live.game = "None", types.SimpleNamespace(lost=False)
    u.handle("found", RELEASE)
    assert u.log == []
    u.app.live.game.lost = True
    u.app.tick()
    assert u.log == ["offer"]


def test_downloading_when_a_game_starts(updates, monkeypatch):
    u = updates()
    monkeypatch.setattr(update_gui.Updates, "_show_progress", lambda self: (setattr(self, "card", object()), u.log.append("progress")))
    monkeypatch.setattr(update_gui.Updates, "_hide", lambda self: (setattr(self, "card", None), u.log.append("hide")))
    monkeypatch.setattr(update_gui.Updates, "_error", lambda self, text: u.log.append(text))
    monkeypatch.setattr(update_gui.threading, "Thread", lambda target, daemon: types.SimpleNamespace(start=lambda: None))
    u.release, u.app.events = RELEASE, types.SimpleNamespace(put=lambda e: None)
    u.update()
    assert u.log == ["progress"]
    u.app.live.phase = "InProgress"
    u.app.tick()
    u.handle("progress", (5, 10))
    u.handle("newer", RELEASE)
    assert u.log == ["progress", "hide"] and u.state == "downloading"  # it goes on, but you don't see it
    u.app.live.phase = "Lobby"
    u.app.tick()
    assert u.log[-1] == "progress"
    u.app.live.phase = "InProgress"
    u.handle("downloaded", "new.exe")
    for _ in range(5):
        u.app.tick()
    assert "restart" not in u.log and len(u.app.waiting) <= 1  # one clock, however often something happens
    u.app.live.phase = "PreEndOfGame"
    u.app.tick()
    assert u.log[-1] == "restart"
    u.state, u.app.live.phase = "downloading", "InProgress"
    u.handle("failed", "no internet")
    u.app.tick()
    assert "no internet" not in u.log
    u.app.live.phase = "Lobby"
    u.app.tick()
    assert u.log[-1] == "no internet"


def test_cancelled_at_the_last_moment(updates, exe):
    u = updates()
    u.exe, new = exe, exe.with_name(exe.name + ".new")
    new.write_bytes(b"MZ")
    u.handle("downloaded", new)  # state is "idle": Cancel was pressed
    assert u.log == [] and not new.exists()


@pytest.mark.parametrize("now,gets", [(github("2.1.9"), "2.1.9"), (github("2.1.6"), "2.1.6"), (OSError("offline"), "2.1.6")])
def test_update_now_takes_the_newest_one(updates, web, exe, monkeypatch, now, gets):
    """The pop-up says 2.1.6, but by the time you click there may be a newer one: straight to that, not one by one."""
    u = updates()
    u.exe, events, titles = exe, [], []
    u.app.events = types.SimpleNamespace(put=events.append)
    u.status, u.bar = types.SimpleNamespace(configure=lambda **kw: None), types.SimpleNamespace(place=lambda **kw: None)
    monkeypatch.setattr(update_gui.Updates, "_show_progress", lambda self: titles.append(self.release.version))
    monkeypatch.setattr(update_gui.threading, "Thread", lambda target, daemon: types.SimpleNamespace(start=target))
    u.handle("found", RELEASE)
    asked = web(now, NEW_EXE)
    u.update()
    for _update, what, value in events:
        u.handle(what, value)
    assert u.state == "ready" and u.release.version == titles[-1] == gets
    assert asked[-1].endswith(f"/v{gets}/{updater.ASSETS[0]}") and u.new.read_bytes() == NEW_EXE


def test_looks_again_while_the_app_is_open(updates, web, monkeypatch):
    """It used to look only once after the start: an app that stayed open never heard of a new version."""
    monkeypatch.setattr(update_gui.threading, "Thread", lambda target, daemon, args=(): types.SimpleNamespace(start=lambda: target(*args)))
    monkeypatch.setattr(update_gui, "__version__", "2.1.6")
    delays = []

    def make(answer):
        u, asked = updates(), web(answer)
        u.app.root.after = lambda ms, fn: (delays.append(ms), u.app.waiting.append(fn))
        u.app.events = types.SimpleNamespace(put=lambda e: u.handle(e[1], e[2]))
        return u, asked
    u, asked = make(github("2.1.6"))
    u._regularly()
    assert len(asked) == 1 and u.log == [] and delays == [update_gui.CHECK_EVERY_MS]
    asked = web(github("2.1.7"))
    u.app.tick()
    assert u.log == ["offer"] and u.release.version == "2.1.7"
    u.close()  # "Later"
    u.app.tick()
    u.check()
    assert u.log.count("offer") == 1  # not every quarter of an hour
    web(github("2.1.8"))
    u.check()
    assert u.log.count("offer") == 2 and u.release.version == "2.1.8"

    u, _asked = make(OSError("offline"))  # e.g. started with Windows, before the internet was there
    delays.clear()
    u.log.clear()
    u.check()
    u.check()
    assert delays == [update_gui.RETRY_MS]  # one retry, not one for each
    web(github("2.1.7"))
    u.app.tick()
    assert u.log == ["offer"]


def test_asked_by_hand(updates, web, monkeypatch):
    monkeypatch.setattr(update_gui.threading, "Thread", lambda target, daemon, args=(): types.SimpleNamespace(start=lambda: target(*args)))
    monkeypatch.setattr(update_gui, "__version__", "2.1.6")
    u, told = updates(skipped="2.1.7"), []
    u.app.events = types.SimpleNamespace(put=lambda e: u.handle(e[1], e[2]))
    for answer in (github("2.1.6"), OSError("offline"), github("2.1.7")):
        web(answer)
        u.check(told.append)
    assert told == ["newest", "failed", "found"] and u.log == ["offer"]  # also a version you skipped before


def test_opening_the_window_looks_too(updates, web, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(update_gui.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(update_gui.threading, "Thread", lambda target, daemon, args=(): types.SimpleNamespace(start=lambda: target(*args)))
    u, asked = updates(), web(github("2.1.0"))
    u.app.events = types.SimpleNamespace(put=lambda e: u.handle(e[1], e[2]))
    u.window_opened()
    u.window_opened()
    assert len(asked) == 1
    now[0] += 61
    u.window_opened()
    assert len(asked) == 2


# ---------------------------------------------------------------- in the real window

from test_sheet import app, root  # noqa: E402, F401 (fixtures)

REAL = update_gui.Updates  # (the shared window has it switched off)


def test_nothing_shows_up_in_the_window_while_you_play(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(REAL, "_regularly", lambda self: None)  # don't really ask GitHub
    s, u, hidden = app.live, REAL(app), app.hidden
    monkeypatch.setattr(app, "updates", u)
    app.hidden = False
    s.forget_game()
    s.draft, s.phase = None, "InProgress"
    app.settings.data.pop("skip_version", None)
    try:
        u.handle("found", RELEASE)
        assert u.card is None and u.state == "waiting"
        app.show_home()
        app._ask_for_update()
        assert app.update_link.cget("text") == "⬆ Version 2.1.6: after your game" and u.card is None
        s.phase = "EndOfGame"
        u._tick()
        assert u.card is not None and u.state == "offer"
        s.phase = "GameStart"
        u._tick()
        assert u.card is None and u.state == "waiting"
    finally:
        u.close()
        u.release, app.hidden, s.phase = None, hidden, "None"
        app.show_live()
