"""The mouse's back and forward buttons, "Back" at the top, and Zest on the pages outside the live screen."""

import types

import pytest
from test_sheet import app, champ_select, in_game, ready_in_game, root, settle  # noqa: F401 (app and root are fixtures)

from lol_matchup_checker import gui
from lol_matchup_checker.data import Lane
from lol_matchup_checker.models import Matchup

FOES = ["Aatrox", "Garen", "Yorick", "Malphite", "Ornn", "Sett", "Fiora", "Camille", "Gnar", "Teemo", "Jax", "Riven"]


@pytest.fixture
def pages(app):  # noqa: F811
    app.follow_league()
    app.live.mascot.set(True)
    app.said_hi, app.job, app.running = True, None, False
    app.opt_vars["sound"].set(False)
    app.trail, app.here = [], -1
    app.show_home()
    yield app
    app.job, app.running, app.selected = None, False, app.sel_by_mode["counters"]
    app.selected.clear()
    app.show_live()
    app.root.update()


def page(app):  # noqa: F811
    """What's really on the screen."""
    if app.live_screen:
        return "live"
    return "home" if app.home_logo else "run" if app.run_shown else app.mode


def results(names=("Darius",)):
    return {"excel": "Counters.xlsx", "min_matches": 100, "rank": "Emerald+", "patch": "26.23", "results": [
        types.SimpleNamespace(target=n, lane=Lane.TOP, failures=[], matchups=[Matchup(f, n, 900, 48.0 + i) for i, f in enumerate(FOES)]) for n in names]}


def test_back_and_forward(pages):
    pages.show_setup("counters")
    pages.travel(-1)
    assert page(pages) == "home"
    pages.travel(1)
    assert page(pages) == "counters"
    pages.travel(1)  # nothing further ahead
    assert page(pages) == "counters"
    pages.travel(-1)
    pages.show_live()  # somewhere else: "Find counters" isn't ahead any more
    pages.travel(1)
    assert page(pages) == "live"
    pages.travel(-1)
    pages.travel(-1)  # nothing before the front page
    assert page(pages) == "home"


def test_forward_after_back_at_the_top(pages):
    pages.show_live()
    pages.live_screen.leave()
    assert page(pages) == "home"
    pages.travel(1)
    assert page(pages) == "live"


def test_started_on_the_live_screen(pages):
    pages.trail, pages.here = [], -1
    pages.show_live()
    pages.travel(-1)  # nothing was before it, but it belongs to the front page
    assert page(pages) == "home"
    pages.travel(1)
    assert page(pages) == "live"


def test_results_come_back(pages):
    pages.show_setup("counters")
    pages.selected[:] = ["Darius"]
    pages.show_run()
    pages._log("[3/14] Garen")
    pages.travel(-1)
    assert page(pages) == "run"  # it's still running: first "Stop"
    pages._job_done(0, results(), False)
    pages.go_up()
    assert page(pages) == "counters"
    pages.selected[:] = ["Garen"]  # what's chosen now doesn't change the old results
    pages.travel(1)
    pages.root.update()
    assert page(pages) == "run" and not pages.running and pages.excel_path == "Counters.xlsx"
    assert "[3/14] Garen" in pages.term.get("1.0", "end") and pages.term.get("1.0", "end").count("Garen") == 1
    assert pages.back_btn.master.title.cget("text") == "Counters: Darius" and str(pages.tabs.tab(1, "state")) == "normal"
    assert pages.time_lbl.cget("text").startswith("Finished in")
    pages.travel(-1)
    pages.travel(-1)
    assert page(pages) == "home"
    pages.travel(1)
    pages.travel(1)
    assert page(pages) == "run"


def test_a_long_way(pages):
    for n in range(100):
        pages.show_setup("counters" if n % 2 else "matchups")
    assert len(pages.trail) == gui.MOST_PAGES and pages.here == gui.MOST_PAGES - 1
    for _ in range(200):
        pages.travel(-1)
    assert page(pages) == "home"


def test_champ_select_opens_the_live_screen_and_back_goes_where_you_were(pages):
    pages.show_setup("matchups")
    pages.draft_seen = False
    champ_select(pages)
    pages._look()
    assert page(pages) == "live"
    pages.travel(-1)
    assert page(pages) == "matchups"
    pages.live.draft = pages.live.last_draft = None
    pages.live.phase = "None"


@pytest.mark.parametrize("system,side", [("win32", {"4": -1, "5": 1}), ("x11", {})])
def test_which_buttons(pages, monkeypatch, system, side):
    """On Windows 4 and 5 are at the side of the mouse. On Linux they are the wheel."""
    bound = {}
    monkeypatch.setattr(gui, "wheel_is_buttons", lambda w: system == "x11")
    monkeypatch.setattr(pages.root, "bind", lambda event, do: bound.__setitem__(event, do))
    monkeypatch.setattr(pages, "travel", lambda step: went.append(step))
    pages._bind_side_buttons()
    assert {f"<Button-{n}>" for n in side} == {e for e in bound if e in ("<Button-4>", "<Button-5>")}
    for button, step in {**side, "8": -1, "9": 1}.items():
        went = []
        bound[f"<Button-{button}>"](None)
        assert went == [step]


def test_the_list_doesnt_scroll_with_the_side_buttons(pages, monkeypatch):
    monkeypatch.setattr(gui, "wheel_is_buttons", lambda w: False)
    pages.show_setup("counters")
    bound = []
    monkeypatch.setattr(pages.grid_scroll, "bind_all", lambda event, do: bound.append(event))
    pages.grid_scroll._wheel(True)
    assert bound == ["<MouseWheel>"]


# ---- Zest

def her(app):  # noqa: F811
    return app.page_zest.zest


def test_zest_is_on_every_page(pages):
    pages.show_setup("counters")
    settle(pages, lambda: her(pages).shown and her(pages).shown[0] == "seek" and her(pages).label.winfo_ismapped())
    pages.show_setup("matchups")
    settle(pages, lambda: her(pages).shown and her(pages).shown[0] == "notes" and her(pages).label.winfo_ismapped())
    pages.selected[:] = ["Darius"]
    pages.mode = "counters"
    pages.show_run()
    settle(pages, lambda: her(pages).shown and her(pages).shown[0] == "loading" and her(pages).label.winfo_ismapped())
    pages._job_done(0, results(), False)
    settle(pages, lambda: "ready" in pages.page_zest.done_once())  # presents them once, then she keeps still
    assert her(pages).next is None and len(her(pages).pictures) == 1 and not her(pages).broken
    pages.show_run()
    pages._job_done(1, {}, False)
    settle(pages, lambda: her(pages).shown and her(pages).shown[0] == "calm")


@pytest.mark.parametrize("size", ["1180x800", "960x680"])
def test_zest_covers_nothing(pages, size):
    before = pages.root.geometry().split("+")[0]
    pages.root.minsize(1, 1)
    pages.root.geometry(size)
    settle(pages, lambda: pages.root.winfo_width() == int(size.split("x")[0]))
    pages.show_setup("counters")
    settle(pages, lambda: her(pages).label.winfo_ismapped())
    label = her(pages).label
    x0, y1 = label.winfo_rootx(), label.winfo_rooty() + label.winfo_height()
    for b in pages.lane_btns.values():
        assert b.winfo_rootx() + b.winfo_width() <= x0
    assert y1 <= pages.sel_strip.winfo_rooty()
    pages.mode = "matchups"
    pages.selected = [f"Champion {n}" for n in range(9)]
    wide = {"excel": "x", "lane": Lane.TOP, "my_champs": pages.selected, "lane_champs": FOES, "failures": [], "rank": "", "patch": "",
            "matchups": [Matchup(m, f, 500, 52.0) for m in pages.selected for f in FOES]}
    pages.show_run()
    pages._job_done(0, wide, False)  # the table takes up the whole width: she's in the bar at the top
    settle(pages, lambda: her(pages).shown and her(pages).shown[0] == "calm" and her(pages).label.winfo_ismapped())
    label, title = her(pages).label, pages.back_btn.master.title
    assert title.winfo_rootx() + title.winfo_width() <= label.winfo_rootx() + 2 and title.cget("text").startswith("Matchups: Champion 0")
    assert label.winfo_rootx() + label.winfo_width() <= pages.excel_btn.winfo_rootx()
    bar = pages.excel_btn.master  # it's lower on Windows: she has to fit in
    bar.pack_propagate(False)
    bar.configure(height=36)
    settle(pages, lambda: bar.winfo_height() == 36)
    her(pages).look_around()
    settle(pages, lambda: her(pages).label.winfo_height() <= 36)
    assert 20 < her(pages).label.winfo_height() <= 36
    pages.root.geometry(before)
    settle(pages, lambda: pages.root.winfo_width() == int(before.split("x")[0]))


def test_zest_can_be_switched_off_everywhere(pages):
    pages.live.mascot.set(False)
    pages.show_setup("counters")
    pages.root.update()
    assert not her(pages).label.winfo_manager()
    pages.live.mascot.set(True)
    pages.mascot_changed()
    settle(pages, lambda: her(pages).label.winfo_ismapped())


def test_zest_is_there_in_a_normal_game(pages):
    pages.show_live()
    ready_in_game(pages)
    pages.live.forget_game()
    in_game(pages, 700)
    pages.live_screen.redraw()
    zest = pages.live_screen.zest
    settle(pages, lambda: zest.shown and zest.shown[0] == "calm" and zest.label.winfo_ismapped())
    assert zest.next is None  # one picture: nothing moves while you play
