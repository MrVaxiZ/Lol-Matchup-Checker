"""Zest on the front page: she says hi once per start, sits down, has ideas now and then, and stops when nobody looks."""

import json
import time

import pytest
from PIL import Image
from test_sheet import app, root, settle  # noqa: F401 (fixtures)

from lol_matchup_checker import zest_home
from lol_matchup_checker.gui import asset


@pytest.fixture
def home(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(zest_home, "EVERY_MS", 5)  # quicker
    monkeypatch.setattr(zest_home, "AFTER_START_MS", 1)
    monkeypatch.setattr(zest_home, "AFTER_PAGE_MS", 1)
    monkeypatch.setattr(zest_home, "REST_S", (0.05, 0.05))
    app.follow_league()
    app.live.mascot.set(True)
    yield app
    app.live.mascot.set(True)
    app.show_live()
    app.root.update()


def watch(app, until, seconds=20):  # noqa: F811
    """What she does until then, in order."""
    seen, end = [], time.time() + seconds
    while time.time() < end:
        app.root.update()
        z = app.home_zest
        if z and z.name and z.label.winfo_ismapped() and (not seen or seen[-1] != z.name):
            seen.append(z.name)
        if until(seen):
            return seen
        time.sleep(0.001)
    raise AssertionError(seen)


def test_the_start(home):
    home.said_hi = False
    home.settings.data.pop("met_zest", None)
    home.show_home()
    seen = watch(home, lambda s: s.count("slide") == 2)  # the very first time she says her name
    assert seen == ["peek", "zest", "sit", "slide", "sit", "slide"] and home.home_zest.place == "logo"
    home.show_setup("counters")
    assert home.home_zest is None
    home.said_hi = False  # the next start
    home.show_home()
    assert watch(home, lambda s: "slide" in s) == ["peek", "hi", "sit", "slide"]


def test_every_visit_something_else_somewhere_else(home):
    home.said_hi, home.zest_was = True, ("logo", "slide")
    was, places = home.zest_was, set()
    for _ in range(25):
        home.show_home()
        watch(home, lambda s: s)
        z = home.home_zest
        now = z.place, z.act
        assert now[0] != was[0] and now[1] != was[1] and z.act in zest_home.PLACES[z.place] and home.zest_was == now
        was = now
        places.add(z.place)
        assert_free(home)
    assert len(places) >= 5


def assert_free(home):
    """She's inside the window, and not over anything but the logo."""
    z, screen = home.home_zest, home.screen
    x0, y0 = z.label.winfo_rootx() - screen.winfo_rootx(), z.label.winfo_rooty() - screen.winfo_rooty()
    x1, y1 = x0 + z.label.winfo_width(), y0 + z.label.winfo_height()
    assert x0 >= 0 and x1 <= screen.winfo_width() and y1 <= screen.winfo_height() and (y0 >= -4 or z.place == "logo")
    for w in (*home.home_cards, z.floor):
        a, b = w.winfo_rootx() - screen.winfo_rootx(), w.winfo_rooty() - screen.winfo_rooty()
        assert x1 <= a or x0 >= a + w.winfo_width() or y1 <= b or y0 >= b + w.winfo_height(), (z.place, z.act)


def go(home, place, act):
    """Open the front page with her exactly there."""
    home.said_hi = True
    home.show_home()
    z = home.home_zest
    home.root.after_cancel(z.next)  # not where she wants
    z.next = None
    home.root.update()
    z.shapes = json.loads(asset("home.json").read_text(encoding="utf-8"))
    z.place, z.act = place, act
    home.zest_was = place, act
    z._go_on()
    home.root.update()
    return z


@pytest.mark.parametrize("place,act", [(p, a) for p, acts in zest_home.PLACES.items() for a in acts])
def test_the_same_thing_in_a_loop(home, place, act):
    z = go(home, place, act)
    assert_free(home)
    seen = watch(home, lambda s: s.count("slide") == 3 and z.at > 5 and len(z.slides) == 81 if act == "slide" else z.kept and z.film is None and z.at == 3)
    assert set(seen) <= {act, "sit"} and (z.place, z.act) == (place, act)
    if act != "slide":  # nothing has to be read any more
        assert len(z.kept) > 30


def test_a_small_window(home):
    """She gets smaller below the cards, or goes somewhere else if there's too little room."""
    home.root.minsize(1, 1)
    z = go(home, "under left", "rope")
    assert z.scale == 1
    home.root.geometry("1180x670")
    settle(home, lambda: z.scale < 1 or z.place != "under left")
    assert_free(home)
    home.root.geometry("1180x600")
    settle(home, lambda: z.place != "under left")
    home.root.update()
    assert_free(home)
    home.root.geometry("1180x800")
    settle(home, lambda: home.root.winfo_height() == 800)


def test_the_logo_under_her_doesnt_change(home):
    """Where she isn't, every picture shows exactly what's there without her."""
    icon, logo = go(home, "logo", "slide")._icon(), home._home_logo
    for x, y in ((20, 40), (64, 64), (40, 90), (100, 30)):
        r, g, b, a = icon.getpixel((x, y))
        assert a == 255 and logo.get(x, y) == (r, g, b)


def test_nothing_to_do_when_hidden_or_switched_off(home):
    home.said_hi = True
    home.show_home()
    watch(home, lambda s: s)
    home.root.withdraw()
    settle(home, lambda: home.home_zest.next is None)
    home.root.deiconify()
    settle(home, lambda: home.home_zest.next is not None)
    home.live.mascot.set(False)
    home.mascot_changed()
    assert home.home_zest is None and home.home_logo.winfo_exists()
    home.live.mascot.set(True)
    home.mascot_changed()
    watch(home, lambda s: s)


def test_leaving_in_the_middle(home):
    home.said_hi = False
    for n in range(12):
        home.said_hi = False
        home.show_home()
        end = time.time() + 0.03 * n
        while time.time() < end:
            home.root.update()
        home.show_live() if n % 2 else home.show_setup("matchups")
        home.root.update()
    assert home.home_zest is None


def test_without_her_pictures_the_front_page_goes_on(home, monkeypatch):
    told = []
    monkeypatch.setattr(zest_home, "asset", lambda name: 1 / 0)
    monkeypatch.setattr(home.root, "report_callback_exception", lambda *e: told.append(e))
    home.show_home()
    settle(home, lambda: told)
    home.root.update()
    assert home.home_zest is None and home.home_logo.winfo_ismapped() and len(told) == 1


@pytest.mark.parametrize("size", ["960x680", "1180x800"])
def test_her_head_fits(home, size):
    home.show_home()
    home.root.geometry(size)
    home.root.minsize(1, 1)
    logo = home.home_logo
    settle(home, lambda: home.root.winfo_height() == int(size.split("x")[1]))
    settle(home, lambda: logo.winfo_ismapped())
    home.root.update()
    assert logo.winfo_rooty() - home.root.winfo_rooty() >= 70 * logo.winfo_width() / 128
    home.root.geometry("1180x800")


def test_her_pictures_are_there():
    places = json.loads(asset("home.json").read_text(encoding="utf-8"))
    assert set(places) == {"peek", "hi", "zest", "sit", "slide", "swing", "rope", "hoop"}
    for name, (_x, _y, w, h) in places.items():
        with Image.open(asset(f"home-{name}.webp")) as film:
            assert film.size == (1.5 * w, 1.5 * h) and film.n_frames >= 4
