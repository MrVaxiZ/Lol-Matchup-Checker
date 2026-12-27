"""Advice during the game: only what's certain, and nothing if there's nothing to say."""

from dataclasses import replace

import pytest

from fake_builds import CHAMP, ITEM, ITEMS_RAW, ROLE_KEY, RUNE, overview, probuilds_page
from lol_matchup_checker import tips
from lol_matchup_checker.builds import Fighter, Items, Mix, Situation, read_overview, read_probuilds, suggest
from lol_matchup_checker.data import Lane

ITEMS = Items(ITEMS_RAW)
DARIUS = read_probuilds(probuilds_page("Darius"), ITEMS), read_overview(overview("Darius", ROLE_KEY["Darius"]), Lane.TOP, "17")
NORMAL = ["Garen", "Zed", "Ahri", "Jinx", "Thresh"]


def ids(*names):
    return [ITEM[n] for n in names]


def play(enemies=NORMAL, mine=(), bought=None, ally=(), seconds=700.0, gold=500, runes=("Conqueror", "Triumph")):
    s = Situation(Fighter(CHAMP["Darius"], ids(*mine)), Lane.TOP, [Fighter(CHAMP["Lee Sin"], ids(*ally)), Fighter(CHAMP["Ornn"])],
                  [Fighter(CHAMP[n], ids(*(bought or {}).get(n, ()))) for n in enemies], gold, seconds, my_runes=tuple(RUNE[x] for x in runes))
    return s, suggest(s, ITEMS, *DARIUS)


def buy(**kw):
    return [t.title for t in tips.to_buy(*play(**kw), ITEMS)]


def watch(**kw):
    return [t.title for t in tips.to_watch(*play(**kw), ITEMS)]


def test_nothing_to_say_in_a_normal_game():
    assert buy(mine=["Boots"]) == [] and watch() == []


def test_healing():
    team = ["Aatrox", "Zed", "Ahri", "Jinx", "Soraka"]
    s, build = play(team, ["Boots"])
    row = next(r.item for r in build.rows if "wounds" in r.item.does)
    tip = next(t for t in tips.to_buy(s, build, ITEMS) if "heal" in t.title)
    assert tip.title == "Aatrox and Soraka heal, and nobody on your team cuts it."
    assert tip.more == "Bramble Vest already cuts it for 800 gold, on the way to Thornmail." and row.name == "Thornmail"
    assert buy(enemies=team, mine=["Boots", "Bramble Vest"]) == buy(enemies=team, mine=["Boots"], ally=["Executioner's Calling"]) == []
    assert watch(mine=["Bloodthirster"], bought={"Garen": ["Bramble Vest"]}) == ["Garen can cut your healing."]
    assert watch(bought={"Garen": ["Bramble Vest"]}) == []  # you don't heal with anything


def test_boots():
    assert buy() == ["11 minutes in, and you have no boots yet."]
    assert buy(seconds=500) == buy(mine=["Boots"]) == buy(mine=["Mercury's Treads"]) == []
    assert buy(runes=("Conqueror", "Magical Footwear")) == []  # can't buy any
    assert buy(runes=()) == []  # not known: could be that


def test_elixir_when_the_build_is_done():
    s, build = play(mine=["Boots"])
    done = [r.item.name for r in build.rows]
    assert buy(mine=done, gold=600) == ["Your build is done: buy an elixir."]
    assert buy(mine=done, gold=400) == buy(mine=[*done, "Elixir of Iron"], gold=600) == []
    more = tips.to_buy(*play(mine=done, gold=600), ITEMS)[0].more
    assert more.startswith("Elixir of ") and "500 gold" in more


def test_who_is_far_ahead():
    big = {"Zed": ["Black Cleaver", "Bastionbreaker"], "Garen": ["Phage"]}
    title, = watch(bought=big)
    assert title.startswith("Zed is far ahead: items worth") and title.endswith("Armor helps most.")
    assert watch(bought={**big, "Ahri": ["Rabadon's Deathcap", "Zhonya's Hourglass"]})[0].startswith("Can survive")  # not alone
    s, build = play(bought=big)
    build.behind = type("B", (), {"champ": CHAMP["Zed"]})()
    assert tips.to_watch(s, build, ITEMS) == []  # that's said already


def test_items_that_save_them():
    assert watch(bought={"Zed": ["Guardian Angel"], "Ahri": ["Zhonya's Hourglass"], "Jinx": ["Edge of Night"]}) == [
        "Can survive a kill: Zed (Guardian Angel) and Ahri (Zhonya's Hourglass). Blocks an ability: Jinx (Edge of Night)."]


def test_true_damage_only_if_its_measured():
    s, build = play()
    build.teams.mixes["Zed"] = Mix(0.7, 0.0, 0.3)  # a guess
    assert tips.to_watch(s, build, ITEMS) == []
    build.teams.mixes["Zed"] = replace(build.teams.mixes["Zed"], source="games")
    assert [t.title for t in tips.to_watch(s, build, ITEMS)] == ["Zed deals a lot of true damage: armor and magic resist don't help."]


@pytest.mark.parametrize("enemies,title", [(["Ahri", "Annie", "Lux", "Jinx", "Morgana"], "4 of 5 enemies deal mostly AP: get magic resist."), (NORMAL, None)])
def test_mostly_one_kind(enemies, title):
    assert buy(enemies=enemies, mine=["Boots"])[:1] == ([title] if title else [])
