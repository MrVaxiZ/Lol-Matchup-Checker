"""Loading in the background never gets stuck, whatever fails, and Refresh always starts over."""

import gc
import threading
import time

import pytest

tk = pytest.importorskip("tkinter")

from fake_builds import CHAMPIONS, ITEMS_RAW, game_data  # noqa: E402
from fake_league_client import session  # noqa: E402
from lol_matchup_checker import gui, ingame, lcu, live_gui  # noqa: E402
from lol_matchup_checker.builds import BuildData  # noqa: E402
from lol_matchup_checker.live import LiveData  # noqa: E402
from lol_matchup_checker.ugg_data import NotFound  # noqa: E402
from test_sheet import GAME, app, root, settle, visible  # noqa: E402, F401 (fixtures)

NAMES = {c["key"]: c["name"] for c in CHAMPIONS}
IDS = [c["key"] for c in CHAMPIONS]


def wait(done, seconds=8.0):
    end = time.time() + seconds
    while not done():
        assert time.time() < end, "stuck"
        time.sleep(0.005)


def slow_sites(tmp_path, items_work=True):
    """Every site is down and takes a moment to say so. Only Riot's item list may work."""
    def fetch(url):
        time.sleep(0.02)
        if items_work and url.endswith("/item.json"):
            return ITEMS_RAW
        raise OSError("down")

    def page(url):
        time.sleep(0.02)
        raise OSError("down")
    data = LiveData(NAMES, "16.24.1", fetch=fetch, cache_dir=tmp_path)
    return data, BuildData(data, CHAMPIONS, page=page)


@pytest.mark.parametrize("items_work", [True, False])
@pytest.mark.parametrize("pool", [3, 5, 12, 40])
def test_jobs_waiting_for_the_same_file_dont_block_it(tmp_path, pool, items_work):
    """What froze v2.2.9: every thread waited for the item list, and no thread was left to load it."""
    gc.collect()  # else the windows of earlier tests may be cleaned up by one of the threads here, which takes them a second each
    data, builds = slow_sites(tmp_path, items_work)
    for cid in IDS[60:65]:
        builds.prefetch_damage(cid)
    builds.prefetch(IDS[100], ("dl:x", "x"))
    data.prefetch([NAMES[c] for c in IDS[:pool]])
    for cid in IDS[:pool]:
        builds.prefetch_players(cid)
        builds.prefetch_person(cid, ("dl:x", "x"))
    builds.prefetch_people()
    wait(lambda: all(j.done() for j in list(data._jobs.values())))
    assert bool(builds.items) == items_work and builds.gave_up(IDS[100], "dl:x")
    data.close()


def test_your_champion_doesnt_wait_for_what_can_wait(tmp_path):
    """Looking up players takes long: the champion you locked in overtakes all of that."""
    data, builds = slow_sites(tmp_path)
    go, order = threading.Event(), []
    builds._load_person = lambda cid, *_a: (go.wait(5), order.append(cid))
    for cid in IDS[:20]:
        builds.prefetch_person(cid, ("dl:x", "x"), "later")
    builds.prefetch(IDS[100])
    wait(lambda: builds._tried(IDS[100], ""))
    assert not order  # not one of them is through
    last = data._jobs[f"person:{IDS[19]}:dl:x"]
    builds.prefetch_person(IDS[19], ("dl:x", "x"))  # and now it's that one you locked in
    wait(last.running)
    go.set()
    wait(lambda: len(order) == 20)  # each of them once
    time.sleep(0.05)
    assert sorted(order) == sorted(IDS[:20])
    data.close()


def test_closing_wakes_up_whoever_waits(tmp_path):
    data, builds = slow_sites(tmp_path)
    hold = threading.Event()
    data._once("a", lambda: hold.wait(5), "shared")
    others = [data._once(f"b{n}", lambda: hold.wait(5), "shared") for n in range(5)]
    data.close()
    assert others[-1].cancelled()
    late = data._once("c", lambda: 1)  # asked for a moment too late
    assert late.cancelled()
    hold.set()


def test_soon_again_then_less_often(tmp_path):
    data, builds = slow_sites(tmp_path)
    now, tries = [1e9], []
    data.clock = lambda: now[0]

    def job():
        tries.append(now[0] - 1e9)
        raise OSError("down")
    for _ in range(400):
        builds._start("x", job)
        wait(lambda: data._jobs["x"].done() and builds.misses["x"] == len(tries))
        now[0] += 1
    assert tries == [0, 3, 13, 43, 163, 283] and builds.trouble()
    builds.try_again()
    builds._start("x", job)
    wait(lambda: len(tries) == 7)
    data.close()


def test_a_champion_nobody_plays_isnt_trouble(tmp_path):
    def fetch(url):
        raise NotFound(url)
    data = LiveData(NAMES, "16.24.1", fetch=fetch, cache_dir=tmp_path)
    data._once("patch", lambda: "16_24", "shared")
    data.prefetch(["Darius"])
    builds, tries = BuildData(data, CHAMPIONS, page=fetch), []
    builds._start("x", lambda: tries.append(1) or fetch("x"))
    wait(lambda: all(j.done() for j in data._jobs.values()) and builds.misses["x"])
    assert not data.trouble() and not builds.trouble()
    data.clock = lambda: time.time() + 60
    builds._start("x", lambda: tries.append(1))
    assert len(tries) == 1
    data.close()


# ---- the whole app

@pytest.fixture
def net(app, monkeypatch):  # noqa: F811
    """A switch for the internet."""
    state = {"up": True}
    make_data, make_builds = live_gui.LiveData, live_gui.BuildData

    def switched(real):
        def ask(*a, **kw):
            time.sleep(0.01)
            if not state["up"]:
                raise OSError("no internet")
            return real(*a, **kw)
        return ask

    def data(*a, **kw):
        d = make_data(*a, **kw)
        d.fetch = switched(d.fetch)
        return d

    def builds(live, champions):
        b = make_builds(live, champions)
        b.page = switched(b.page)
        return b
    monkeypatch.setattr(live_gui, "LiveData", data)
    monkeypatch.setattr(live_gui, "BuildData", builds)
    monkeypatch.setattr(live_gui, "FIRST_TRY_MS", 100)
    app.live_screen.try_after = 100
    s, others = app.live, ["Garen", "Aatrox", "Yorick", "Jax", "Fiora", "Camille", "Ornn", "Sett"]
    pool = s.pools["top"]
    s.pools["top"] = others  # Darius isn't in it
    s.like = {n: ["dl:x", "x"] for n in [*others, "Darius"]}
    for path in s.data.dir.glob("*.json"):
        path.unlink()
    s.reload()
    yield state
    s.pools["top"], s.like = pool, {}
    state["up"] = True


def tell(app, kind, data):  # noqa: F811
    """News from the League client."""
    app.live.q.put((kind, data, time.perf_counter()))
    app.root.update()


def lock_in(app, champion=122):  # noqa: F811
    tell(app, "phase", "ChampSelect")
    tell(app, "session", session("top", [("jungle", 64, True), ("top", champion, True), ("middle", 103, True), ("bottom", 222, True), ("utility", 117, True)],
                                 (266, 113, 145, 238, 89)))


def play(app, gold=500):  # noqa: F811
    tell(app, "session", None)
    tell(app, "phase", "InProgress")
    tell(app, "game", ingame.read_game(game_data("Darius", [list(p) for p in GAME[0]], [list(p) for p in GAME[1]], gold, 60)))


def test_locked_in_outside_the_pool_while_the_internet_is_gone(app, net):  # noqa: F811
    """As it happened: no data for the champion, then a new game, with Refresh in between."""
    net["up"] = False
    lock_in(app)
    settle(app, lambda: "Couldn't load any runes for Darius yet" in visible(app))
    net["up"] = True
    settle(app, lambda: "Couldn't load" not in visible(app) and "Main tree" in visible(app) or "Conqueror" in visible(app))  # by itself
    net["up"] = False
    for path in app.live.data.dir.glob("*.json"):
        path.unlink()
    app.live.reload()
    play(app)
    settle(app, lambda: "Couldn't load any builds for Darius yet" in visible(app))
    app.live_screen.try_after = 10**6  # not by itself this time
    app.live.builds.misses.update({k: 9 for k in app.live.builds.misses})
    net["up"] = True
    app.live_screen.refresh()
    settle(app, lambda: "gold to go" in visible(app))
    tell(app, "phase", "EndOfGame")
    tell(app, "phase", "Lobby")
    lock_in(app)
    settle(app, lambda: "Runes to take" in visible(app) and "Loading" not in visible(app))
    play(app, 700)
    settle(app, lambda: "gold to go" in visible(app))


def test_refresh_helps_when_something_hangs(app, net):  # noqa: F811
    hang = threading.Event()
    play(app)
    settle(app, lambda: "gold to go" in visible(app))
    data = app.live.data
    app.live.builds.pro.clear(), app.live.builds.overview.clear(), app.live.builds.setups.clear()
    data._jobs["pro:122"] = data._once("hangs", lambda: hang.wait(20))
    settle(app, lambda: "gold to go" not in visible(app))
    app.live_screen.refresh()
    settle(app, lambda: "gold to go" in visible(app))
    assert app.live.data is not data and data.closed
    hang.set()


def test_an_error_is_written_down_and_painted_over(app, net, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    play(app)
    settle(app, lambda: "gold to go" in visible(app))
    screen = app.live_screen
    paint, broken = screen.build_view.paint_build, [True]

    def fails(*a):
        if broken[0]:
            raise ValueError("halfway")
        paint(*a)
    monkeypatch.setattr(screen.build_view, "paint_build", fails)
    screen.sig.clear()
    app.live.q.put(("data", None, 0.0))
    errors = tmp_path / "lol-matchup-checker" / "errors.txt"
    settle(app, errors.exists)
    assert not screen.sig and "ValueError: halfway" in errors.read_text(encoding="utf-8")
    broken[0] = False
    app.live.q.put(("data", None, 0.0))
    settle(app, lambda: "build" in screen.sig)  # the next news draws all of it
    app.live.q.put(("session", {"myTeam": 5}, 0.0))  # nonsense
    app.live.q.put(("region", "KR", 0.0))
    settle(app, lambda: app.live.region == "KR")  # what came after it still arrived
    app.live.region = "EUW"


def test_following_the_client_goes_on_after_an_error(monkeypatch):
    seen, errors = [], []
    monkeypatch.setattr(lcu, "FIND_EVERY_SECONDS", 0.01)
    monkeypatch.setattr(threading, "excepthook", lambda e: errors.append(e.exc_type))
    w = lcu.Watcher(lambda *a: None, finder=type("F", (), {"find": lambda self: "creds"})())
    monkeypatch.setattr(w.stopped, "wait", lambda _s=0: time.sleep(0.01) or w.stopped.is_set())

    def odd(_creds):
        seen.append(1)
        raise KeyError("something new")
    monkeypatch.setattr(w, "_session", odd)
    threading.Thread(target=w._run, daemon=True).start()  # (the app of the other tests has switched off start())
    wait(lambda: len(seen) >= 3)
    w.stop()
    assert set(errors) == {KeyError}


def test_errors_dont_fill_the_disk(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(gui, "MAX_ERRORS_SIZE", 2000)
    for _ in range(50):
        gui.note_error(ValueError, ValueError("x" * 100), None)
    assert (tmp_path / "lol-matchup-checker" / "errors.txt").stat().st_size < 3000
