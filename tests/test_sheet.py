"""Drawing again without flashing: only what's different is touched, and the result is the same as drawn from scratch."""

import gc
import io
import random
import time
from dataclasses import replace
from tkinter import font as tkfont
from types import SimpleNamespace

import pytest

tk = pytest.importorskip("tkinter")

from fake_builds import CHAMPIONS, ITEM, FakeDeepLol, game_data, page, with_builds  # noqa: E402
from fake_league_client import session  # noqa: E402
from fake_ugg import make_fetch  # noqa: E402
from lol_matchup_checker import gui, ingame, lcu, live_gui, update_gui  # noqa: E402
from lol_matchup_checker.builds import BuildData, icon_name  # noqa: E402
from lol_matchup_checker.live import Job, LiveData, parse_session  # noqa: E402
from lol_matchup_checker.sheet import Button, Frame, Label, Sheet  # noqa: E402


@pytest.fixture(scope="module")
def root():
    """One window for all tests here, like the app has. (Tk's objects mustn't be cleaned up by another thread.)"""
    try:
        window = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    window.geometry("1180x800+0+0")
    gc.disable()
    yield window
    window.destroy()
    gc.enable()
    gc.collect()


def look(widget) -> tuple:
    """Everything that makes up a widget on the screen, with all that's in it."""
    manager = widget.winfo_manager()
    where = {k: str(v) for k, v in getattr(widget, f"{manager}_info")().items() if k != "in"} if manager in ("pack", "grid", "place") else {}
    options = {k: str(widget.cget(k)) for k in widget.keys()}
    drawn = [(widget.type(i), widget.coords(i), widget.itemcget(i, "image" if widget.type(i) == "image" else "fill")) for i in widget.find_all()] if isinstance(widget, tk.Canvas) else []
    inside = [c for c in widget.winfo_children() if not isinstance(c, tk.Menu)]
    packed = widget.pack_slaves()
    inside.sort(key=lambda c: (packed.index(c) if c in packed else 999, *(int(c.grid_info().get(k, 0)) if c.grid_info() else 0 for k in ("row", "column"))))
    columns = [widget.grid_columnconfigure(n)["weight"] for n in range(8)]
    return (type(widget).__name__, manager, where, options, columns, drawn,
            widget.winfo_ismapped() and (widget.winfo_x(), widget.winfo_y(), widget.winfo_width(), widget.winfo_height()), [look(c) for c in inside])


def everything(widget) -> list:
    return [widget, *(w for c in widget.winfo_children() for w in everything(c))]


def difference(a, b, path="") -> str:
    """Where two looks() differ, in short."""
    if type(a) is not type(b) or not isinstance(a, (tuple, list, dict)):
        return "" if a == b else f"{path}: {a!r} | {b!r}"
    if len(a) != len(b):
        return f"{path}: {len(a)} | {len(b)} parts: {str(a)[:200]} | {str(b)[:200]}"
    if isinstance(a, dict):
        return next((d for k in a if (d := difference(a[k], b.get(k), f"{path}/{k}"))), "")
    return next((d for n, (x, y) in enumerate(zip(a, b)) if (d := difference(x, y, f"{path}/{n}"))), "")


# ---- the sheet itself

def test_only_the_difference_is_touched(root):
    frame = tk.Frame(root, bg="#000000")
    frame.pack()
    sheet, pressed = Sheet(frame), []

    def draw(gold, banner=False, colors=()):
        sheet.begin()
        Label(sheet, text="What to build").pack()
        if banner:
            Label(Frame(sheet, bg="#111111"), text="behind").pack()
            sheet.children[-1].pack(fill="x")
        rows = Frame(sheet, bg="#222222")
        rows.pack()
        for n in range(6):
            Label(rows, text=f"item {n}", **({"fg": colors[n]} if n < len(colors) else {})).grid(row=n, column=0)
        Label(sheet, text=f"{gold} gold to go").pack(side="bottom")
        Button(sheet, "press", lambda: pressed.append(gold)).pack()
        sheet.show()
        root.update()
    def named(start):
        return next(w for w in everything(frame) if w.winfo_class() == "Label" and w.cget("text").startswith(start))
    draw(500)
    before, gold, button, first = everything(frame), named("500"), named("press"), named("item 0")
    draw(450)
    assert everything(frame) == before and gold.cget("text") == "450 gold to go"  # the very same widgets
    button._command()
    assert pressed == [450]  # a button does what the latest drawing says
    draw(450, banner=True)
    after = everything(frame)
    assert set(before) < set(after) and len(after) == len(before) + 2
    assert [w.winfo_class() for w in frame.pack_slaves()] == ["Label", "Frame", "Frame", "Label", "Label"]
    draw(450, banner=False, colors=["#ff0000"])
    assert everything(frame) == before and first.cget("fg") == "#ff0000"
    draw(450)
    assert first.cget("fg") == tk.Label(root).cget("fg")  # back to what it was without a color


def test_random_changes_end_up_like_drawn_from_scratch(root):
    rnd = random.Random(7)

    def describe(parent, seed, depth=0):
        r = random.Random(seed)
        grid = r.random() < 0.4
        for n in range(r.randint(1, 5)):
            if r.random() < 0.25:
                continue
            if depth < 3 and r.random() < 0.45:
                node = Frame(parent, bg=r.choice(["#101010", "#303030"]), **r.choice([{}, {"padx": 3}]))
                describe(node, seed * 7 + n + r.randint(0, 1) * rnd.randint(0, 1), depth + 1)
            elif r.random() < 0.2:
                node = Button(parent, r.choice("xy"), print, padx=r.choice([2, 5]))
            else:
                node = Label(parent, text=r.choice(["a", "bb", "ccc"]) * r.randint(1, 3), **r.choice([{}, {"fg": "#00ff00"}, {"bg": "#0000ff"}]))
            if grid:
                node.grid(row=n, column=r.randint(0, 1), **r.choice([{}, {"sticky": "e"}, {"padx": (2, 4)}]))
            elif r.random() < 0.1:
                node.place(relx=1.0, rely=0.0, anchor="ne")
            else:
                node.pack(**r.choice([{}, {"side": "left"}, {"side": "bottom", "fill": "x"}, {"anchor": "w", "pady": 4}]))
        if grid and r.random() < 0.5 and hasattr(parent, "grid_columnconfigure"):
            parent.grid_columnconfigure(1, weight=1)

    def frame():
        f = tk.Frame(root, width=400, height=400, bg="#000000")
        f.place(x=0, y=0, width=400, height=400)
        return Sheet(f)
    kept = frame()
    for _ in range(150):
        fresh, seed, state = frame(), rnd.randint(0, 25), rnd.getstate()
        for sheet in (kept, fresh):
            rnd.setstate(state)
            sheet.begin()
            top = Frame(sheet, bg="#000000")
            describe(top, seed)
            top.pack()
            sheet.show()
        root.update()
        assert not difference(look(kept.widget)[-1], look(fresh.widget)[-1]), seed
        fresh.widget.destroy()


# ---- the real screen

@pytest.fixture(scope="module")
def app(root, tmp_path_factory):
    from PIL import Image
    for left_over in root.winfo_children():  # of the tests above, or they'd take up room
        left_over.destroy()
    tmp_path, monkeypatch = tmp_path_factory.mktemp("app"), pytest.MonkeyPatch()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("LMC_LOCKFILE", str(tmp_path / "none"))
    monkeypatch.setattr(gui.ChampionCatalog, "start", lambda self: None)
    monkeypatch.setattr(update_gui, "Updates", lambda app: SimpleNamespace(check=lambda *_a: None, window_opened=lambda: None, release=None))
    monkeypatch.setattr(gui.single, "listen", lambda show: None)
    monkeypatch.setattr(live_gui.Watcher, "start", lambda self: None)
    monkeypatch.setattr(ingame.GameWatcher, "start", lambda self: None)
    site = FakeDeepLol()
    fetch = with_builds(make_fetch({c["key"]: c["name"] for c in CHAMPIONS}), site)
    monkeypatch.setattr(live_gui, "LiveData", lambda names, version, **kw: LiveData(
        names, "16.24.1", fetch=fetch, cache_dir=tmp_path / "live", clock=lambda: site.now + time.monotonic(), **kw))

    def picture(url):
        if not url.endswith(".png"):
            return page(url)
        out = io.BytesIO()
        Image.new("RGB", (64, 64), (hash(url) & 255, 90, 120)).save(out, "PNG")
        return out.getvalue()
    monkeypatch.setattr(live_gui, "BuildData", lambda live, champions: BuildData(live, champions, page=picture))
    app = gui.App(root)
    app.champions = CHAMPIONS
    for c in CHAMPIONS:
        app.icons.add(c["name"], picture("x.png"))
    app.follow_league()
    app.lane = "top"
    app.live.saved_lane = live_gui.Lane.TOP
    app.show_live()
    for name in ("Darius", "Jinx", "Ahri"):
        app.live_screen.add_to_pool(name)
    yield app
    app.live.stop()
    monkeypatch.undo()


def settle(app, done, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end:
        app.root.update()
        if done():
            app.root.update()
            return
        time.sleep(0.01)
    raise AssertionError("not there in time")


ALLIES = [("jungle", 64, True), ("top", 122, False), ("middle", 103, True), ("bottom", 222, False), ("utility", 117, False)]
LOCKED = [(p, c, True) for p, c, _l in ALLIES]


def champ_select(app, allies=ALLIES, enemies=(0, 0, 0, 0, 0), **kw):
    s = app.live
    s.phase = "ChampSelect"
    s.draft = s.last_draft = parse_session(session(allies=allies, enemies=enemies, **kw))


GAME = ([("Darius", "TOP", ["Doran's Shield"]), ("Lee Sin", "JUNGLE", []), ("Ahri", "MIDDLE", []), ("Jinx", "BOTTOM", []), ("Lulu", "UTILITY", [])],
        [("Aatrox", "TOP", ["Phage"]), ("Sejuani", "JUNGLE", []), ("Zed", "MIDDLE", []), ("Kai'Sa", "BOTTOM", []), ("Leona", "UTILITY", [])])


def in_game(app, gold, mine=(6, 50, 0, 0), theirs=(6, 50, 0, 0), items=("Doran's Shield",), seconds=400):
    allies, enemies = [list(p) for p in GAME[0]], [list(p) for p in GAME[1]]
    allies[0] = ["Darius", "TOP", list(items), mine]
    enemies[0].append(theirs)
    app.live.phase = "InProgress"
    app.live.game = ingame.read_game(game_data("Darius", allies, enemies, gold, seconds))


def sheets(app):
    return {n: getattr(app.live_screen, n) for n in ("left", "right", "teams", "ban_box", "pool_strip")}


def ready_in_game(app):
    app.live.set_like(122, "", "")
    app.live.was_behind = False
    b = app.live.builds
    in_game(app, 300)
    app.live_screen.redraw()
    settle(app, lambda: b.ready(122) and b.runes)
    picture = next(iter(app.icons.raw.values()))
    for name in [*map(icon_name, b.items.by_id.values()), *(f"rune {i}" for i in b.runes.by_id)]:
        app.icons.add(name, picture)  # all there from the start: here it's only about the drawing
    app.live_screen.redraw()
    app.root.update()


def test_gold_changes_only_a_text(app):
    ready_in_game(app)
    before = {n: everything(s.widget) for n, s in sheets(app).items()}
    exposed = []
    for w in sum(before.values(), []):
        w.bind("<Expose>", lambda e: exposed.append(e.widget), add="+")
        w.bind("<Unmap>", lambda e: exposed.append(e.widget), add="+")
    texts = {w: w.cget("text") for w in sum(before.values(), []) if isinstance(w, tk.Label)}
    in_game(app, 340)
    app.live_screen.redraw()
    app.root.update()
    assert {n: everything(s.widget) for n, s in sheets(app).items()} == before  # not one widget was replaced
    changed = [w.cget("text") for w, text in texts.items() if w.cget("text") != text]
    assert changed and all("gold" in t for t in changed) and len(changed) == 1
    assert not exposed
    in_game(app, 420)  # enough for something: only that line gets longer
    app.live_screen.redraw()
    app.root.update()
    after = sum((everything(s.widget) for s in sheets(app).values()), [])
    assert set(sum(before.values(), [])) < set(after) and len(after) - len(texts) < 200


def test_every_change_looks_like_drawn_from_scratch(app):
    """Through all the screens, in any order: what's kept from before must not leave a trace."""
    screen, s = app.live_screen, app.live
    ready_in_game(app)
    s.set_like(122, "mid:raidergo", "RaiderGO")
    settle(app, lambda: s.builds.ready(122, "mid:raidergo"))
    aatrox, ahead = (266, 0, 145, 0, 0), (9, 90, 4, 0)
    settings = [
        lambda: champ_select(app), lambda: champ_select(app, my_ban=0), lambda: champ_select(app, enemies=aatrox),
        lambda: champ_select(app, LOCKED, aatrox), lambda: champ_select(app, LOCKED),
        lambda: in_game(app, 300), lambda: in_game(app, 1200), lambda: in_game(app, 500, seconds=20),
        lambda: in_game(app, 700, theirs=ahead), lambda: in_game(app, 200, theirs=ahead, items=("Doran's Shield", "Phage", "Boots")),
        lambda: setattr(s, "draft", None) or setattr(s, "phase", "None") or s.forget_game(),
        lambda: s.set_like(122, "mid:raidergo", "RaiderGO"), lambda: s.set_like(122, "", ""),
        lambda: s.set_like(122, "riot:EUW1:Nobody#1", "Nobody"),
        lambda: setattr(s, "build_asked", not s.build_asked), lambda: setattr(s, "rune_asked", not s.rune_asked),
        lambda: setattr(s, "behind_asked", not s.behind_asked), lambda: setattr(s, "advice_asked", not s.advice_asked), lambda: setattr(s, "ban_asked", not s.ban_asked),
        lambda: s.pool(s.lane()[0]).reverse(),
        lambda: s.garbage.append("healing"), lambda: s.garbage.append("boots"), s.garbage.clear, lambda: in_game(app, 900, seconds=720, items=("Boots",)),
        lambda: in_game(app, 900, seconds=720),
        *(lambda state=state: setattr(s, "importing", live_gui.Import(state, (s.runes_now().advice.page.perks if ready_page() else ()), (3, "Old")))
          for state in ("", "busy", "done", "full", "failed")),
    ]

    def ready_page():
        return s.runes_now() and not isinstance(s.runes_now().advice, str)

    for change in settings:  # everything that's needed is loaded before it's compared
        change()
        screen.redraw()
        for _ in range(12):
            app.root.update()
            time.sleep(0.02)
    settle(app, lambda: not [f for f in s.data._jobs.values() if not f.done()], 20)
    rnd, seen = random.Random(3), set()
    for _ in range(150):
        change = rnd.choice(settings)
        change()
        for _ in range(3):
            screen.redraw()
            app.root.update()
        patched = {n: look(sheet.widget) for n, sheet in sheets(app).items()}
        for sheet in sheets(app).values():
            for w in sheet.widget.winfo_children():
                w.destroy()
            sheet.shown = []
        screen.sig.clear()
        for _ in range(3):
            screen.redraw()
            app.root.update()
        fresh = {n: look(sheet.widget) for n, sheet in sheets(app).items()}
        for name in fresh:
            assert not difference(patched[name], fresh[name]), (name, s.phase)
        seen.add(screen.title_lbl.cget("text"))
    assert seen == {"Live", "Champ select", "Runes", "In game"}
    s.garbage.clear()


def test_their_damage_is_remembered_during_a_game(app):
    ready_in_game(app)
    s = app.live
    teams = s.build(s.situation()).teams
    off = teams.physical - 0.07
    s.their_damage = (s.their_damage[0], (off, teams.mixes))  # what's on the screen, a little off by now
    assert s.build(s.situation()).teams.physical == off
    s.their_damage = ((1, 2, 3), (off, teams.mixes))  # other enemies: another game
    assert s.build(s.situation()).teams.physical == teams.physical


def test_trying_a_site_again_keeps_the_build(app):
    """A site that's down is asked again after a while. Until it answers, the build stays where it is."""
    ready_in_game(app)
    builds = app.live.builds
    before = everything(app.live_screen.left.widget)
    builds.live._jobs["pro:122"] = Job(lambda: None)  # being tried again right now
    in_game(app, 310)
    app.live_screen.redraw()
    app.root.update()
    assert everything(app.live_screen.left.widget) == before


def visible(app) -> str:
    app.live_screen.redraw()
    app.root.update()
    return " | ".join(w.cget("text") for w in everything(app.root) if isinstance(w, tk.Label) and w.winfo_viewable() and w.cget("text"))


def test_everything_has_its_place(app):
    screen, s = app.live_screen, app.live
    champ_select(app, enemies=(266, 0, 0, 0, 0))
    text = visible(app)
    assert screen.setup.winfo_viewable() and "Your best pick vs Aatrox" in text and "Best counters vs Aatrox" in text
    ours, theirs = (w for w in screen.teams.widget.winfo_children())
    ours, theirs = sorted((ours, theirs), key=lambda w: w.winfo_rootx())
    for top, below in ((ours, screen.left.widget), (theirs, screen.side)):  # the cards of both rows line up
        assert abs(top.winfo_rootx() - below.winfo_rootx()) <= 1 and abs(top.winfo_width() - below.winfo_width()) <= 2
    in_game(app, 300)
    text = visible(app)
    assert not screen.setup.winfo_viewable() and "What to build" in text and "Buy now" in text and "+ add" not in text
    s.phase, s.draft, s.game = "None", None, None
    text = visible(app)
    assert screen.setup.winfo_viewable() and not screen.side.winfo_viewable() and not screen.teams.widget.winfo_viewable()
    assert "Ready for champ select" in text


def test_a_big_pool_leaves_room_to_add_one(app):
    screen, pool = app.live_screen, app.live.pool(live_gui.Lane.TOP)
    before = list(pool)
    app.live.phase, app.live.draft, app.live.game = "None", None, None
    pool.extend(n for n in ("Garen", "Aatrox", "Yorick", "Mordekaiser", "Heimerdinger", "Aurelion Sol", "Nunu & Willump") if n not in pool)
    visible(app)
    entry = next(w for w in everything(screen.setup) if isinstance(w, tk.Entry) and w.get() == "+ add a champion")
    assert entry.winfo_rootx() + entry.winfo_width() < app.root.winfo_rootx() + app.root.winfo_width()
    pool[:] = before


def test_options_window(app):
    from lol_matchup_checker.options_gui import OptionsWindow, Switch
    s = app.live
    s.ban_asked = False
    window = OptionsWindow(app)
    app.root.update()
    switches = [w for w in everything(window.top) if isinstance(w, Switch)]
    assert len(switches) == 15 and [c["name"] for c, _b in window.likes] == s.pool(s.lane()[0])
    switches[0].event_generate("<Button-1>")
    app.root.update()
    assert not s.ban_tips.get() and s.ban_asked and app.settings.data["live"]["ban_tips"] is False  # saved, and no need to ask
    switches[0].event_generate("<Button-1>")
    window.update_btn._command()
    assert window.update_btn.cget("text") == "Checking…"
    for result, text in (("newest", "newest version"), ("failed", "Try again")):
        window._looked_for_updates(result)
        assert text in window.update_btn.cget("text")
    window.top.destroy()
    window._looked_for_updates("newest")  # closed in the meantime
    s.on_top.set(True)  # the switches are gone, the settings aren't
    s.on_top.set(False)
    assert s.ban_tips.get()


def test_runes_go_into_league(app, tmp_path):
    """By a click, and by itself if that's switched on: once per champ select, and not again after you change them."""
    from fake_league_client import FakeLeagueClient, rune_page
    s, screen = app.live, app.live_screen
    ready_in_game(app)
    client = FakeLeagueClient().start()
    client.max_pages = 9

    def draft_starts(*a, **kw):
        s.handle("phase", "Lobby", 0.0)
        s.handle("phase", "ChampSelect", 0.0)
        champ_select(app, *a, **kw)

    def news():  # what the client's own news does
        s.q.put(("status", "connected", 0.0))
        settle(app, lambda: s.q.empty() and s.importing.state != "busy")
        screen.redraw()
        app.root.update()

    def click(text):
        next(w for w in everything(screen.left.widget) if isinstance(w, tk.Label) and text in w.cget("text")).event_generate("<Button-1>")
        settle(app, lambda: s.importing.state != "busy")
        screen.redraw()
        app.root.update()

    def shown():
        return [w.cget("text") for w in everything(screen.left.widget) if isinstance(w, tk.Label)]

    try:
        s.watcher.creds, s.watcher.connected = lcu.parse_lockfile(client.write_lockfile(tmp_path).read_text()), True
        draft_starts(LOCKED)
        news()
        assert not client.writes  # never without being asked
        click("Import into League")
        page = s.rune_state().advice.page
        assert client.pages[-1]["name"] == "Peel Darius" and tuple(client.pages[-1]["selectedPerkIds"]) == page.perks and len(page.perks) == 9
        assert "✓  In League" in shown() and "Import into League" not in shown()

        client.pages, client.writes = [], []
        click("Always import")
        news()
        assert s.rune_import.get() and app.settings.data["live"]["rune_import"] is True
        assert not client.writes  # that page was imported a moment ago
        draft_starts()  # not locked in yet
        news()
        assert not client.writes
        champ_select(app, LOCKED)
        news()
        assert [p["name"] for p in client.pages] == ["Peel Darius"] and "✓  In League" in shown()
        client.writes = []
        champ_select(app, LOCKED, (266, 0, 0, 0, 0))
        news()
        assert not client.writes  # someone else picked: yours stay as they are, changed by hand or not
        s.set_like(122, "mid:raidergo", "RaiderGO")
        settle(app, lambda: s.builds.ready(122, "mid:raidergo"))
        news()
        assert tuple(client.pages[-1]["selectedPerkIds"]) == s.rune_state().advice.page.perks and len(client.pages) == 1

        client.pages, client.max_pages, client.writes = [rune_page(7, "My own", current=True)], 1, []
        draft_starts(LOCKED)
        news()
        assert not client.writes and any("Replace \"My own\"?" in t for t in shown())
        click("Replace it")
        assert [p["name"] for p in client.pages] == ["Peel Darius"]
        client.stop()
        s.handle("phase", "GameStart", 0.0)
        news()
        assert not s.rune_state()
    finally:
        s.rune_import.set(False)
        s.watcher.creds, s.watcher.connected = None, False
        s.set_like(122, "", "")


def test_point_at_a_number_to_see_the_abilities(app):
    s, view = app.live, app.live_screen.build_view
    ready_in_game(app)
    in_game(app, 300)
    settle(app, lambda: len(s.builds.dealt) >= 5 and {238, 266, 145, 89} <= set(s.builds.abilities))
    app.live_screen.redraw()
    app.root.update()
    shown = lambda: [w.cget("text") for w in everything(view.tip.top) if isinstance(w, tk.Label) and w.cget("text")]  # noqa: E731
    numbers = [w for w in everything(app.live_screen.right.widget) if isinstance(w, tk.Label) and w.cget("text")[-2:] in ("AD", "AP", "TD")]
    numbers.sort(key=lambda w: (w.winfo_rooty(), w.winfo_rootx()))
    # true damage only for Zed and Leona, who have Ignite: not for Aatrox (Teleport) and Sejuani (Smite, not upgraded yet)
    assert len(numbers) == 3 + 2 + 2 + 3 + 2 + 3
    seen = []
    for w in numbers:
        w.event_generate("<Enter>")
        app.root.update()
        seen.append(shown())
        w.event_generate("<Leave>")
        assert not view.tip.open()
    assert seen[0][0] == "Who deals physical damage" and "Zed" in seen[0] and "87%" in seen[0]
    assert [x for x in seen if x[0] == "Who deals true damage"] == [["Who deals true damage", "Zed", "9%", "Leona", "7%", "of their own damage"]]
    zed = next(x for x in seen if x[0] == "Zed's physical damage")
    assert zed[1:] == ["Q", "Razor Shuriken", "E", "Shadow Slash", "R", "Death Mark", "and basic attacks"]
    assert ["Zed's true damage", "Ignite"] in seen
    numbers[0].event_generate("<Enter>")
    in_game(app, 340)  # a redraw while it's open: it stays, and goes away with what it belongs to
    app.live_screen.redraw()
    app.root.update()
    assert view.tip.open()
    champ_select(app)
    app.live_screen.redraw()
    app.root.update()
    assert not view.tip.open()


def test_click_a_summoner_spell_to_time_it(app, monkeypatch):
    s, screen = app.live, app.live_screen
    now = [1000.0]
    monkeypatch.setattr(ingame.time, "monotonic", lambda: now[0])
    ready_in_game(app)
    in_game(app, 300, seconds=555.4)
    screen.redraw()
    app.root.update()

    def clickable():
        return [w for w in everything(screen.teams.widget) if isinstance(w, tk.Label) and str(w.cget("cursor")) == "hand2"]

    def texts():
        return [w.cget("text") for w in everything(screen.teams.widget) if isinstance(w, tk.Label) and w.cget("text")]
    assert not s.spell_timers.get() and not clickable()  # only if you switched it on
    try:
        s.spell_timers.set(True)
        screen.redraw()
        settle(app, lambda: s.builds.cooldowns)
        screen.redraw()
        app.root.update()
        assert "click a spell when it's used" in texts()
        assert len({(w.winfo_rootx(), w.winfo_rooty()) for w in clickable() if w.cget("image")}) == 8 + 10 - 2  # not yours, and no Smite
        s.click_spell("enemy Zed", "SummonerSmite")
        assert not s.timers
        s.click_spell("enemy Zed", "SummonerFlash")
        assert s.timers == {("enemy Zed", "SummonerFlash"): 555 + 300 - 5}  # on the game's clock: 14:10
        screen.redraw()
        app.root.update()
        assert "4:55" in texts() and "Flash 14:10" in texts() and "click a spell when it's used" not in texts()
        build, moved = everything(screen.left.widget), [w.winfo_rootx() for w in everything(screen.teams.widget)]
        now[0] += 61
        screen.redraw()
        app.root.update()
        assert "3:54" in texts() and everything(screen.left.widget) == build
        assert [w.winfo_rootx() for w in everything(screen.teams.widget)] == moved  # nothing jumps around
        s.click_spell("enemy Zed", "SummonerDot")
        screen.redraw()
        assert any(t.startswith("I ") and "F 14:10" in t for t in texts())
        s.click_spell("enemy Zed", "SummonerDot")  # a mistake
        assert list(s.timers) == [("enemy Zed", "SummonerFlash")]
        in_game(app, 340, seconds=616.4)  # the game says the same time
        assert s.spell_left("enemy Zed", "SummonerFlash") == 234
        now[0] += 234
        screen.redraw()
        assert not s.timers and "Flash 14:10" not in texts()
        s.click_spell("enemy Zed", "SummonerFlash")
        s.handle("phase", "EndOfGame", 0.0)
        assert not s.timers
    finally:
        s.spell_timers.set(False)
        s.timers.clear()


def test_the_game_stays_on_the_screen_when_its_over_or_gone(app, monkeypatch):
    s, screen = app.live, app.live_screen
    monkeypatch.setattr(s.watcher, "refresh", lambda: None)
    ready_in_game(app)

    def news(kind, data):
        s.handle(kind, data, 0.0)
        screen.redraw()
        app.root.update()

    def title():
        return screen.title_lbl.cget("text"), str(screen.title_lbl.cget("fg"))

    def cards():
        return [w.cget("text") for part in ("left", "right") for w in everything(getattr(screen, part).widget) if isinstance(w, tk.Label)]

    def start(seconds=700):
        news("phase", "ChampSelect")
        champ_select(app)
        screen.redraw()
        assert title()[0] == "Champ select" and not s.game
        news("session", None)
        news("phase", "GameStart")
        news("phase", "InProgress")
        in_game(app, 700, seconds=seconds)
        news("game", s.game)
        assert title() == ("In game", gui.C["gold"]) and "What to build" in cards()

    start()
    before = cards()
    for phase in ("WaitingForStats", "PreEndOfGame", "EndOfGame", "None", "Lobby", "Matchmaking", "ReadyCheck"):  # a normal end
        news("phase", phase)
        assert title() == ("Game ended", gui.C["gold"]) and cards() == before, phase
    start()  # champ select: the old one makes room
    game = s.game
    news("game", replace(game, lost=True))  # it stopped answering
    assert title() == ("Disconnected", "#ff3b3b") and cards() == before
    news("phase", "None")  # and the League client closed as well
    assert title()[0] == "Disconnected" and cards() == before
    news("phase", "Reconnect")
    news("phase", "InProgress")
    s.timers["enemy Zed", "SummonerFlash"] = 900
    news("game", replace(game, seconds=760, read_at=time.monotonic()))
    assert title()[0] == "In game" and s.timers  # back in the same game
    news("phase", "None")  # only the League client crashed
    assert title()[0] == "In game"

    news("game", replace(game, lost=True))
    screen.refresh_btn._command()
    settle(app, lambda: s.data)
    screen.redraw()
    assert title()[0] == "Live" and not s.situation()  # forgotten
    news("game", None)
    news("game", replace(game, lost=True))  # too late
    assert title()[0] == "Live"

    start()
    screen.refresh_btn._command()  # while it's running nothing goes away
    app.root.update()
    assert title()[0] == "In game" and "What to build" in cards()
    news("phase", "EndOfGame")
    news("phase", "GameStart")  # the next one without champ select, a custom game for example
    assert not s.game and not s.over
    s.phase = "None"
    s.forget_game()


def test_a_box_pops_up_next_to_it_on_the_left_monitor(app, monkeypatch):
    monkeypatch.setattr(gui, "monitors", lambda _w: [(0, 0, 2560, 1400), (-1920, 0, 0, 1040)])
    ready_in_game(app)
    view, root = app.live_screen.build_view, app.root
    root.geometry("1180x800+-1500+0")
    root.update()
    try:
        number = next(w for w in everything(app.live_screen.right.widget) if isinstance(w, tk.Label) and w.cget("text").endswith(" AD"))
        assert number.winfo_rootx() < 0
        number.event_generate("<Enter>")
        root.update()
        box = view.tip.top
        assert 0 <= box.winfo_rootx() - number.winfo_rootx() <= 20
        assert 0 <= box.winfo_rooty() - (number.winfo_rooty() + number.winfo_height()) <= 10
        number.event_generate("<Leave>")
    finally:
        root.geometry("1180x800+0+0")
        root.update()


def test_all_pros_in_the_menu(app):
    """Tk gives an entry without a value its label: "All pros" used to be saved as a player."""
    s, screen, darius = app.live, app.live_screen, next(c for c in CHAMPIONS if c["name"] == "Darius")
    ready_in_game(app)
    s.set_like(122, "mid:raidergo", "RaiderGO")
    menu = screen.like_menu(app.root, darius)
    assert menu.chosen.get() == "mid:raidergo"
    menu.invoke(0)
    assert s.like_for(122) == ("", "") and "Darius" not in s.like
    assert screen.like_menu(app.root, darius).chosen.get() == menu.entrycget(0, "value")


def test_two_of_the_same_champion(app):
    s, screen = app.live, app.live_screen
    ready_in_game(app)
    in_game(app, 300)
    s.game.enemies[2] = replace(s.game.enemies[2], champion="aatrox")  # as Aatrox is there already
    screen.redraw()
    app.root.update()
    text = [w.cget("text") for w in everything(screen.right.widget) if isinstance(w, tk.Label)]
    assert "Aatrox (Top)" in text and "Aatrox (Mid)" in text
    try:
        s.spell_timers.set(True)
        settle(app, lambda: screen.redraw() or s.builds.cooldowns)
        s.click_spell("enemy Aatrox (Mid)", "SummonerFlash")
        screen.redraw()
        strip = [w.cget("text") for w in everything(screen.teams.widget) if isinstance(w, tk.Label)]
        assert sum(t.startswith("Flash ") for t in strip) == 1  # only for that one
    finally:
        s.spell_timers.set(False)
        s.timers.clear()


def tips_table(app) -> list[list[str]]:
    """What's written in each row, without the X."""
    if not crosses(app):
        return []
    rows: dict[int, list[str]] = {}
    for cell in sorted(crosses(app)[0].master.master.winfo_children(), key=lambda c: int(c.grid_info()["column"])):
        texts = [w for w in everything(cell) if isinstance(w, tk.Label) and w.cget("text") not in ("", "✕")]
        rows.setdefault(int(cell.grid_info()["row"]), []).extend(w.cget("text") for w in sorted(texts, key=lambda w: w.winfo_rooty()))
    return [rows[r] for r in sorted(rows)]


def crosses(app) -> list[tk.Widget]:
    return sorted((w for w in everything(app.live_screen.right.widget) if isinstance(w, tk.Label) and w.cget("text") == "✕"), key=lambda w: w.winfo_rooty())


def test_throw_a_tip_away_and_get_it_back(app, monkeypatch):
    from lol_matchup_checker.options_gui import GarbageBin, OptionsWindow
    ready_in_game(app)
    s, screen, now = app.live, app.live_screen, [1000.0]
    monkeypatch.setattr("lol_matchup_checker.build_gui.time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(s, "advice_asked", True)
    monkeypatch.setattr(s, "garbage", [])
    monkeypatch.setattr(app.live_screen, "right_height", app.px(700))

    def draw():
        in_game(app, 300, items=("Doran's Shield",), seconds=720)
        s.game.enemies[2].champion, s.game.enemies[4].champion = "shaco", "evelynn"
        screen.redraw()
        app.root.update()
    draw()
    before = tips_table(app)
    assert [r[0] for r in before if r[0] in ("Important", "Useful", "Info")] == ["Important", "Useful", "Info"]  # each once, in this order
    boots = next(n for n, r in enumerate(before) if "no boots yet" in " ".join(r))
    crosses(app)[boots].event_generate("<Button-1>")
    app.root.update()
    after = tips_table(app)
    assert len(after) == len(before) - 1 and "no boots yet" not in str(after) and s.garbage == ["boots"]
    crosses(app)[0].event_generate("<Button-1>")  # a double click doesn't throw away the one that took its place
    app.root.update()
    assert tips_table(app) == after
    assert app.settings.data["live"]["garbage"] == ["boots"]  # saved: it's the same in the next game
    draw()
    assert tips_table(app) == after
    now[0] += 5
    while crosses(app):
        crosses(app)[0].event_generate("<Button-1>")
        app.root.update()
        now[0] += 5
    assert len(s.garbage) >= len(before)
    assert "Tips" not in [w.cget("text") for w in everything(screen.right.widget) if isinstance(w, tk.Label)]

    s.garbage.append("something from a newer version")
    window = OptionsWindow(app)
    many = len(s.garbage) - 1
    assert window.bin.cget("text") == f"Open ({many})"
    garbage = GarbageBin(window)
    assert len(garbage.rows) == many
    garbage.bring_back("boots")
    app.root.update()
    assert "no boots yet" in str(tips_table(app)) and "boots" not in s.garbage and window.bin.cget("text") == f"Open ({many - 1})"
    garbage.bring_back(*list(garbage.rows))
    app.root.update()
    assert tips_table(app) == before and not garbage.top.winfo_exists() and window.bin.cget("text") == "Empty"
    assert s.garbage == ["something from a newer version"]
    window.top.destroy()


def test_the_tips_fit_below_the_enemies(app, monkeypatch):
    """However many there are, in every size of the window: nothing is cut off at the bottom."""
    ready_in_game(app)
    s, screen = app.live, app.live_screen
    was = app.root.geometry()
    app.root.minsize(1, 1)
    monkeypatch.setattr(s, "garbage", [])
    seen = set()
    try:
        for size in ("960x680", "1100x760", "1180x800", "1280x1000"):
            app.root.geometry(size)
            for asked in (True, False):
                monkeypatch.setattr(s, "advice_asked", asked)
                monkeypatch.setattr(s, "build_asked", True)
                in_game(app, 700, items=("Doran's Shield",), seconds=720)
                for p, champion, items in zip(s.game.enemies, ("malzahar", "evelynn", "ahri", "akali", "soraka"),
                                              (["Mejai's Soulstealer"], ["Zhonya's Hourglass"], ["Banshee's Veil"], [], [])):
                    p.champion, p.items = champion, [ITEM[i] for i in items]
                s.game.me.full = True
                for _ in range(4):
                    app.root.update()
                    screen.redraw()
                card, rows = screen.right.widget, crosses(app)
                seen.add(len(rows))
                assert rows and all(w.winfo_rooty() + w.winfo_reqheight() <= card.winfo_rooty() + card.winfo_height() for w in rows), size
                question = "These are tips for this game." in [w.cget("text") for w in everything(card) if isinstance(w, tk.Label)]
                assert not question if asked else question or size == "960x680"
    finally:
        app.root.geometry(was)
        app.root.update()
    assert len(seen) > 1 and max(seen) <= 6


def test_portraits_fill_the_team_strips(app, monkeypatch):
    """As big as five of them fit, the countdowns included. The gold border says which one is you."""
    s, screen = app.live, app.live_screen
    ready_in_game(app)
    was = app.root.geometry()
    app.root.minsize(1, 1)
    sizes = {}
    try:
        settle(app, lambda: s.builds.prefetch_cooldowns() or s.builds.cooldowns)
        for size in ("960x680", "1180x800"):
            app.root.geometry(size)
            heights = set()
            for timers in (False, True):
                s.spell_timers.set(timers)
                s.option_changed(s.spell_timers)  # (switched off, the running ones are gone too)
                in_game(app, 300, seconds=555)
                if timers:
                    s.click_spell("enemy Zed", "SummonerFlash")
                for _ in range(4):
                    app.root.update()
                    screen.redraw()
                labels = [w for w in everything(screen.teams.widget) if isinstance(w, tk.Label)]
                assert "you" not in [w.cget("text") for w in labels]
                heights.add(screen.teams.widget.winfo_height())
                for card in screen.teams.widget.winfo_children():
                    strip = card.winfo_children()[-1] if len(card.winfo_children()[-1].winfo_children()) == 5 else card.winfo_children()[0]
                    assert all(c.winfo_reqwidth() <= strip.winfo_width() / 5 for c in strip.winfo_children()), size
                clocks = [w for w in labels if ":" in w.cget("text") and w.cget("image")]
                assert len(clocks) == timers
                for w in clocks:  # a time that's cut off would be a wrong one
                    assert tkfont.Font(font=w.cget("font")).measure(w.cget("text")) <= w.winfo_width()
            assert len(heights) == 1  # nothing below moves when a timer starts
            sizes[size] = screen.portrait(60)
    finally:
        s.spell_timers.set(False)
        s.timers.clear()
        app.root.geometry(was)
        app.root.update()
    assert 42 < sizes["960x680"] < sizes["1180x800"] == 60
