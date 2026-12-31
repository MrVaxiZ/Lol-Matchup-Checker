"""Zest: the right mood at the right time, no more work than needed, and never "you won" when that isn't certain."""

import time

import pytest
from fake_builds import ITEM
from fake_league_client import FakeLeagueClient
from test_sheet import app, champ_select, in_game, ready_in_game, root, settle  # noqa: F401 (app and root are fixtures)

from lol_matchup_checker import lcu
from lol_matchup_checker.ingame import _won

STRONG = ("Stridebreaker", "Plated Steelcaps", "Death's Dance", "Sterak's Gage", "Thornmail")


def stats(won, game=7, **more):
    return {"gameId": game, "gameEndedInEarlySurrender": False, "teamEarlySurrendered": False,
            "teams": [{"teamId": 100, "isPlayerTeam": True, "isWinningTeam": won},
                      {"teamId": 200, "isPlayerTeam": False, "isWinningTeam": not won}], **more}


SESSION = {"gameData": {"gameId": 7}}


@pytest.mark.parametrize("data,session,won", [
    (stats(True), SESSION, True), (stats(False), SESSION, False),
    ({**stats(True), "teams": stats(True)["teams"][::-1]}, SESSION, True), ({**stats(False), "teams": stats(False)["teams"][::-1]}, SESSION, False),
    (stats(True, game=6), SESSION, None), (stats(True), None, None), (stats(True), {"gameData": {"gameId": 0}}, None),  # maybe another game's
    (stats(True, gameEndedInEarlySurrender=True), SESSION, None), (stats(False, teamEarlySurrendered=True), SESSION, None),  # a remake
    ({**stats(True), "teams": [{**t, "isWinningTeam": False} for t in stats(True)["teams"]]}, SESSION, None),
    ({**stats(True), "teams": stats(True)["teams"][:1]}, SESSION, None), (None, SESSION, None), ({}, SESSION, None), ([], [], None)])
def test_result_from_the_client(data, session, won):
    assert lcu.read_result(data, session) is won


@pytest.mark.parametrize("result,seconds,won", [("Win", 1500, True), ("Lose", 1500, False), ("Win", 200, None), ("Draw", 1500, None), (None, 1500, None)])
def test_result_from_the_game(result, seconds, won):
    end = {"EventID": 9, "EventName": "GameEnd", **({"Result": result} if result else {})}
    assert _won({"events": {"Events": [{"EventID": 0, "EventName": "GameStart"}, end]}}, seconds) is won
    assert _won({"events": {"Events": []}}, seconds) is None


def test_the_client_is_asked_until_it_knows(tmp_path, monkeypatch):
    monkeypatch.setattr(lcu, "RESULT_EVERY_SECONDS", 0.05)
    client, got = FakeLeagueClient().start(), []
    client.answers[lcu.GAME_PATH] = SESSION
    client.answers[lcu.RESULT_PATH] = stats(False, game=6)  # still the last game's
    client.state["phase"] = "InProgress"
    watcher = lcu.Watcher(lambda kind, data, at: got.append((kind, data)), lcu.Finder(client.write_lockfile(tmp_path)))
    watcher.start()

    def wait(done):
        end = time.time() + 8
        while not done() and time.time() < end:
            time.sleep(0.02)
        assert done()
    try:
        wait(lambda: client.subscribed("phase"))
        time.sleep(0.2)
        client.set("phase", "EndOfGame")
        time.sleep(0.4)
        assert not [k for k, _d in got if k == "result"]
        client.answers[lcu.RESULT_PATH] = stats(True)
        wait(lambda: ("result", True) in got)
    finally:
        watcher.stop()
        client.stop()


# ---- on the screen

def mood(app):
    app.live_screen.redraw()
    return app.live_screen.zest.mood


@pytest.fixture
def live(app):  # noqa: F811
    ready_in_game(app)
    s = app.live
    s.forget_game()
    s.draft = s.last_draft = None
    s.phase = "None"
    yield s
    s.mascot.set(True)
    s.forget_game()
    s.draft = s.last_draft = None
    s.phase = "None"
    app.live_screen.redraw()


def test_moods(app, live):  # noqa: F811
    assert mood(app) == "waiting"
    champ_select(app)
    assert mood(app) == "champ-select"
    live.forget_game()
    in_game(app, 700)
    assert mood(app) == "calm"  # nothing special
    in_game(app, 700, theirs=(9, 90, 4, 0))
    assert mood(app) == "behind"
    in_game(app, 700, items=STRONG)
    assert mood(app) == "far-ahead"
    live.game.lost = True
    assert mood(app) == "disconnected"
    live.game.lost, live.phase, live.over = False, "EndOfGame", True
    assert mood(app) == "calm"  # nobody knows yet
    live.handle("result", True, 0.0)
    assert mood(app) == "win"
    live.handle("result", False, 0.0)  # it can't be both
    assert mood(app) == "calm"
    live.won = False
    assert mood(app) == "lose"
    live.mascot.set(False)
    assert mood(app) == "" and not app.live_screen.zest.label.winfo_manager()


def test_a_late_result_of_the_last_game_doesnt_count(app, live):  # noqa: F811
    in_game(app, 700)
    live.handle("result", True, 0.0)
    assert live.won is None


def test_far_ahead_doesnt_flicker(app, live):  # noqa: F811
    in_game(app, 700, items=STRONG)
    assert mood(app) == "far-ahead"
    live.game.enemies[0].items[:] = [ITEM[x] for x in STRONG[:4]]  # closer, but still behind you
    assert mood(app) == "far-ahead"
    live.was_ahead = False
    live.game.enemies[0].items[:] = [ITEM[x] for x in STRONG]
    assert mood(app) == "calm"


def test_moves_only_when_she_should(app, live):  # noqa: F811
    zest = app.live_screen.zest
    app.live_screen.redraw()
    settle(app, lambda: zest.film is None and len(zest.pictures) == 72)
    assert zest.next and zest.label.winfo_ismapped() and not zest.broken
    app.root.withdraw()  # nobody can see her: no more work
    settle(app, lambda: zest.next is None)
    app.root.deiconify()
    settle(app, lambda: zest.next is not None)
    in_game(app, 700, theirs=(9, 90, 4, 0))
    app.live_screen.redraw()
    settle(app, lambda: zest.shown and zest.shown[0] == "behind" and zest.next is None and len(zest.pictures) == 1)
    in_game(app, 700, items=STRONG)
    app.live_screen.redraw()
    settle(app, lambda: "far-ahead" in live.zest_did)  # once, then only the pose is left
    assert zest.next is None and len(zest.pictures) == 1 and zest.label.winfo_ismapped() and not zest.broken


def test_without_her_pictures_the_app_goes_on(app, live, monkeypatch):  # noqa: F811
    zest, told = app.live_screen.zest, []
    monkeypatch.setattr("lol_matchup_checker.zest_gui.asset", lambda name: 1 / 0)
    monkeypatch.setattr(app.root, "report_callback_exception", lambda *e: told.append(e))
    zest.hide()
    app.live_screen.redraw()
    settle(app, lambda: zest.broken)
    assert len(told) == 1 and mood(app) == "" and not zest.label.winfo_manager()
    zest.broken = False
