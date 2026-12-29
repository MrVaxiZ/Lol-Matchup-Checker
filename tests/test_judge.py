"""Does an item make sense in this game? With what pros and u.gg's players really built on Jarvan IV in December 2026."""

import json
from pathlib import Path

import pytest

from fake_builds import CHAMP, ITEM, ITEMS_RAW, game_data
from lol_matchup_checker.builds import Fighter, Items, Overview, ProGame, Situation, _protection, fits, is_ahead, read_overview, read_teams, suggest, useless
from lol_matchup_checker.data import Lane
from lol_matchup_checker.ingame import read_game

ITEMS = Items(ITEMS_RAW)
JARVAN = json.loads((Path(__file__).parent / "fixtures" / "jarvan.json").read_text(encoding="utf-8"))
PROS = [ProGame(versus, items) for versus, items in JARVAN["pros"]]
OVERVIEW = read_overview(JARVAN["overview"], Lane.JG, "17")
MOSTLY_AP, MOSTLY_AD = ("Ahri", "Lux", "Morgana", "Elise", "Jinx"), ("Zed", "Talon", "Jinx", "Lee Sin", "Leona")
MIXED = ("Darius", "Elise", "Ahri", "Jinx", "Leona")
CORE = ("Black Cleaver", "Death's Dance", "Frozen Heart")
OWNED = ("Black Cleaver", "Plated Steelcaps", "Death's Dance", "Eclipse")


def item(name):
    return ITEMS.by_id[ITEM[name]]


def fighter(name, *items):
    return Fighter(CHAMP[name], [ITEM[i] for i in items])


def play(enemies, mine=(), core=(), streak=0):
    s = Situation(fighter("Jarvan IV", *mine), Lane.JG, [fighter(n) for n in ("Darius", "Zed", "Jinx", "Leona")],
                  [fighter(e) if isinstance(e, str) else fighter(*e) for e in enemies], 1500, 1500.0, streak=streak)
    return suggest(s, ITEMS, PROS, OVERVIEW, core=[ITEM[i] for i in core], like="Agurin" if core else "")


def todo(build):
    return [r.item.name for r in build.rows if not r.owned]


def teams(*enemies):
    return read_teams(Situation(fighter("Jarvan IV"), Lane.JG, [], [fighter(e) if isinstance(e, str) else fighter(*e) for e in enemies]), ITEMS)


def test_frozen_heart_against_four_mages():
    """The game this is for: the player's core has Frozen Heart, but it's the last thing you need."""
    for mine in ((), OWNED, (*OWNED, "Maw of Malmortius")):
        build = play(MOSTLY_AP, mine, CORE)
        assert "Frozen Heart" not in todo(build)
        assert build.left_out[0].name == "Frozen Heart" and build.left_out[1] == "4 of 5 enemies deal mostly AP"
        last = build.rows[-1] if mine else build.rows[0]
        assert not last.owned and (last.item.stats[3] >= 40 if mine else last.item.name == "Black Cleaver")
    assert "Frozen Heart" in todo(play(MOSTLY_AD, OWNED[:2], CORE)) and "Frozen Heart" in todo(play(MIXED, OWNED[:2], CORE))
    assert play(MOSTLY_AD, OWNED[:2], CORE).left_out is None


def test_stay_alive_on_a_streak():
    almost = (*OWNED, "Maw of Malmortius")
    assert todo(play(MOSTLY_AP, almost, CORE)) == ["Spirit Visage"]
    build = play(MOSTLY_AP, almost, CORE, streak=5)
    assert todo(build) == ["Guardian Angel"] and build.rows[-1].why[0] == "5 kills without dying: stay alive"
    assert todo(play(MIXED, (), streak=5))[:3] == todo(play(MIXED, ()))[:3]  # not for the first two items: they win fights


def test_what_counts_as_ahead():
    def ahead(mine, theirs, streak=0):
        return is_ahead(Situation(fighter("Jarvan IV", *mine), Lane.JG, [], [fighter("Ahri", *theirs)], streak=streak), ITEMS)
    assert ahead(OWNED, OWNED[:2]).why == "you're far ahead: stay alive"
    assert ahead(OWNED, OWNED) is None and ahead((), (), 2) is None
    assert ahead((), (), 8).worth > ahead((), (), 3).worth > 0


def test_useless():
    mages, fighters, both = teams(*MOSTLY_AP), teams(*MOSTLY_AD), teams(*MIXED)
    assert useless(item("Frozen Heart"), mages) and useless(item("Force of Nature"), fighters)
    assert "AD" in useless(item("Force of Nature"), fighters)
    for name in ("Death's Dance", "Guardian Angel", "Jak'Sho, The Protean", "Plated Steelcaps", "Heartsteel"):  # they give more than armor
        assert not useless(item(name), mages)
    assert not any(useless(i, both) for i in ITEMS.by_id.values() if i.finished)


def test_what_you_have_makes_the_same_worth_less():
    def armor(have, physical=0.5):
        return _protection(physical, 75, 0, have)
    assert abs(armor((0, 0))) < 1e-9 and armor((75, 0)) < armor((40, 0)) < 0
    assert armor((0, 60)) > 0  # they'd rather hit you with the rest then
    assert armor((0, 0), 0.8) > 0.4 > -0.4 > armor((0, 0), 0.2)
    why = [w for _x, w in fits(item("Spirit Visage"), teams(*MIXED), (75.0, 0.0))]
    assert "your build has no magic resist yet" in why or "good against magic damage" in why


def test_passives_need_the_right_enemies():
    def worth(name, *enemies):
        t = teams(*enemies)
        return sum(x for x, _w in fits(item(name), t)) - _protection(t.physical, 75, 0), [w for _x, w in fits(item(name), t)]
    casters, attackers = ("Zed", "Talon", "Ahri", "Pantheon", "Leona"), ("Jax", "Jinx", "Yasuo", "Ahri", "Leona")
    assert worth("Frozen Heart", *casters)[0] < 0 < worth("Frozen Heart", *attackers)[0]
    assert "slows the attacks of Jax, Jinx and Yasuo" in worth("Frozen Heart", *attackers)[1]
    assert "none of them relies on basic attacks" in worth("Frozen Heart", *casters)[1]
    healed = ("Soraka", "Ahri", "Lux", "Zed", "Talon")  # Soraka never hits you, so Thornmail doesn't cut her healing
    assert "it wouldn't cut anyone's healing" in worth("Thornmail", *healed)[1]
    assert "cuts the healing of Aatrox" in worth("Thornmail", "Aatrox", *healed[1:])[1]


@pytest.mark.parametrize("events, kills, deaths, streak", [
    ("", 0, 0, 0), ("KKK", 3, 0, 3), ("KKDKKKK", 6, 1, 4), ("KKD", 2, 1, 0), ("KoKo", 2, 0, 2),
    ("K", 5, 2, 0), ("", 4, 0, 4),  # the list doesn't match the scoreboard: only what's still certain
])
def test_kill_streak(events, kills, deaths, streak):
    raw = game_data("Darius", [("Darius", "TOP", [], (9, 50, kills, deaths))], [("Aatrox", "TOP", [])])
    me, foe = "ORDER0", "CHAOS0"
    who = {"K": (me, foe), "D": (foe, me), "o": ("ORDER3", foe)}
    raw["events"]["Events"] = [{"EventID": n, "EventName": "ChampionKill", "KillerName": who[e][0], "VictimName": who[e][1]}
                               for n, e in enumerate(events)]
    game = read_game(raw)
    assert game.me.streak == streak and game.enemies[0].streak == 0


USUAL = json.loads((Path(__file__).parent / "fixtures" / "usual_builds.json").read_text(encoding="utf-8"))  # u.gg, Emerald+, patch 16.24
BY_KEY = {c["key"]: c for c in CHAMP.values()}


@pytest.mark.parametrize("cid, lane, core, late", USUAL, ids=[BY_KEY[u[0]]["id"] for u in USUAL])
def test_every_kind_of_champion(cid, lane, core, late):
    """Real builds of 37 champions in all roles, against one-sided and mixed teams: always a full build that makes sense."""
    overview = Overview([], core, 10_000, [[(i, 50 * share, 100 * share) for i, share in slot] for slot in late], 30_000)
    has_boots = any(i.boots for i in ITEMS.finished(core))  # three of them: that's for the pro games to tell
    for enemies in (MOSTLY_AP, MOSTLY_AD, MIXED, ("Ornn", "Sejuani", "Malphite", "Vayne", "Leona")):
        for mine in ([], core):
            for streak in (0, 5):
                s = Situation(Fighter(BY_KEY[cid], mine), Lane[lane], [fighter(n) for n in ("Garen", "Lee Sin", "Orianna", "Caitlyn")],
                              [fighter(e) for e in enemies if CHAMP[e]["key"] != cid], 900, 1500.0, streak=streak)
                build = suggest(s, ITEMS, [], overview)
                bought = [r.item for r in build.rows]
                assert len(bought) >= 5 and len(set(bought)) == len(bought) and sum(i.boots for i in bought) == has_boots
                assert not [i.name for i in bought if i not in ITEMS.finished(mine) and useless(i, build.teams)]
                if not mine and enemies == MOSTLY_AP:
                    assert "Plated Steelcaps" not in todo(build)
