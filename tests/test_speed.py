"""What makes the app fast stays that way. No stopwatch (other PCs are slower): these count the work instead."""

import tkinter as tk
from types import SimpleNamespace

import pytest
from test_sheet import app, champ_select, in_game, ready_in_game, root, settle  # noqa: F401 (app and root are fixtures)


@pytest.fixture
def pages(app):  # noqa: F811
    app.said_hi = True
    yield app
    app.selected = app.sel_by_mode["counters"]
    app.selected.clear()
    app.show_live()
    app.root.update()


def find_counters(app):  # noqa: F811
    app.show_setup("counters")
    settle(app, lambda: app.grid.items)
    return app.grid


def spot(grid, name):
    x0, y0, x1, y1 = grid.canvas.coords(grid.items[name][0])
    return SimpleNamespace(x=round((x0 + x1) / 2), y=round((y0 + y1) / 2))


def test_few_widgets_for_many_champions(pages):
    grid = find_counters(pages)
    assert len(grid.items) == len(pages.champions) > 150

    def count(w):
        return 1 + sum(count(c) for c in w.winfo_children())
    assert count(pages.screen) < 80


def test_choosing_champions(pages):
    grid = find_counters(pages)
    c = grid.canvas
    for name in ("Darius", "Aatrox", pages.champions[-1]["name"]):
        assert grid.at(spot(grid, name).x, spot(grid, name).y) == name
    grid._click(spot(grid, "Darius"))
    assert pages.selected == ["Darius"] and c.itemcget(grid.items["Darius"][0], "fill") == "#c8aa6e"
    grid._point("Ahri")
    assert c.itemcget(grid.items["Ahri"][0], "fill") == "#26323d" and str(c.cget("cursor")) == "hand2"
    grid._point(None)
    assert c.itemcget(grid.items["Ahri"][0], "fill") == "#151c23" and not str(c.cget("cursor"))
    grid._click(spot(grid, "Darius"))
    assert not pages.selected and c.itemcget(grid.items["Darius"][0], "fill") == "#151c23"
    row = grid.high + 2 * grid.gap
    assert grid.at(grid.cell - 1, row - 1) is None and grid.at(grid.cols * grid.cell + 5, 5) is None and grid.at(5, 99999) is None


def test_searching(pages):
    grid = find_counters(pages)
    pages.search.set("dari")
    assert list(grid.items) == ["Darius"]
    pages._search_enter()
    assert pages.selected == ["Darius"] and len(grid.items) == len(pages.champions)
    pages.search.set("nobody is called that")
    assert not grid.items and grid.at(20, 20) is None
    pages.search.set("")
    pages._clear_selection()
    assert not pages.selected and len(grid.items) == len(pages.champions)


def test_an_icon_that_comes_later(pages):
    name = "Zyra"
    data = pages.icons.raw.pop(name.lower())
    pages.icons.images = {k: v for k, v in pages.icons.images.items() if k[0] != name.lower()}
    grid = find_counters(pages)
    assert grid.canvas.type(grid.items[name][2]) == "text"  # its first two letters
    pages.icons.add(name, data)
    grid.icon_came(name)
    assert grid.canvas.type(grid.items[name][2]) == "image"


def test_the_grid_follows_the_window(pages):
    grid = find_counters(pages)
    before, size = grid.cols, pages.root.geometry().split("+")[0]
    pages.root.minsize(1, 1)
    pages.root.geometry("980x700")
    settle(pages, lambda: grid.cols < before)
    pages.root.geometry(size)
    settle(pages, lambda: grid.cols == before)


def test_the_live_screen_is_drawn_once(app, monkeypatch):  # noqa: F811
    """The second time it's known how much room there will be."""
    ready_in_game(app)
    app.live.mascot.set(False)
    drawn = []
    view = type(app.live_screen.build_view)
    real = view.paint_why
    monkeypatch.setattr(view, "paint_why", lambda self, *a: (drawn.append(1), real(self, *a)))
    in_game(app, 700)
    app.show_live()
    for _ in range(20):
        app.root.update()
    app.show_home()
    app.root.update()
    drawn.clear()
    app.show_live()
    settle(app, lambda: drawn)
    for _ in range(20):
        app.root.update()
    assert len(drawn) == 1
    app.live.mascot.set(True)


def test_a_wrong_guess_about_the_room_is_put_right(app):  # noqa: F811
    ready_in_game(app)
    champ_select(app, enemies=(266, 0, 0, 0, 0))
    app.live_screen.redraw()
    app.root.update()
    screen = app.live_screen
    app.live_sizes = {("game", *k[1:]): (3, True, True, 123) for k in app.live_sizes}
    in_game(app, 700)
    screen.redraw()
    settle(app, lambda: screen.right_height == screen.right.widget.winfo_height() > 200)
    assert not screen.narrow and screen.room > 3


def test_window_events_come_once(app):  # noqa: F811
    """Not once for everything in the window."""
    assert not {"<Map>", "<Configure>"} & set(app.root.bind())
    got = []
    from lol_matchup_checker.window import bind_window
    bind_window(app.root, "<Configure>", got.append)
    app.show_home()
    app.root.update()
    assert not [e for e in got if e.widget is not app.root]


def test_fonts_stay_loaded(app):  # noqa: F811
    kept = {str(w.cget("font")) for w in app._fonts}
    assert "TkDefaultFont" in kept and len(kept) >= len(app.f) and all(isinstance(w, tk.Label) for w in app._fonts)
