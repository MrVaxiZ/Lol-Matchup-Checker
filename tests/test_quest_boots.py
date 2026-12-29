"""Bot laners' boots: once the role quest is done the game doesn't list them any more, but they're still there."""

import time

import pytest

from fake_builds import CHAMP, ITEM, ITEMS_RAW, game_data
from lol_matchup_checker.builds import Fighter, Items, Overview, Situation, is_behind, suggest
from lol_matchup_checker.data import Lane
from lol_matchup_checker.ingame import ANY_BOOTS, GamePlayer, QuestBoots, read_game
from lol_matchup_checker.tips import _boots

ITEMS = Items(ITEMS_RAW)
SWORD, DAGGER, POTION = "Long Sword", "Dagger", "Health Potion"


class Play:
    """A game as an app sees it: only what's in the normal slots."""

    def __init__(self, position="BOTTOM", me="Jinx", foe="Kai'Sa"):
        self.position, self.me, self.foe = position, me, foe
        self.boots, self.seconds, self.gold = QuestBoots(), 0, 500

    def see(self, mine, theirs=(), gold=None, after=30):
        self.seconds += after
        self.gold = self.gold if gold is None else gold
        self.game = read_game(game_data(self.me, [(self.me, self.position, list(mine)), ("Lulu", "UTILITY", [])],
                                        [(self.foe, self.position, list(theirs)), ("Leona", "UTILITY", [])], self.gold, self.seconds))
        self.boots.follow(self.game, ITEMS)
        return self.names(self.game.me)

    @staticmethod
    def names(player):
        return [ITEMS.by_id[i].name for i in player.items]


def test_boots_stay_yours_after_the_quest():
    p = Play()
    p.see(["Kraken Slayer"], gold=1100)
    p.see(["Kraken Slayer", "Berserker's Greaves"], gold=0)
    assert not p.game.me.quest_done
    assert p.see(["Kraken Slayer"], gold=340, after=200) == ["Kraken Slayer", "Berserker's Greaves"] and p.game.me.quest_done
    assert p.see(["Kraken Slayer", SWORD], gold=10) == ["Kraken Slayer", SWORD, "Berserker's Greaves"]  # and from then on
    assert p.see(["Kraken Slayer", "Infinity Edge"], gold=0, after=300)[-1] == "Berserker's Greaves"


def test_the_other_bot_laner_too_but_nobody_else():
    p = Play()
    p.see([], ["Berserker's Greaves", "Phage"])
    p.see([], ["Phage"], after=100)
    assert p.names(p.game.enemies[0]) == ["Phage", "Berserker's Greaves"] and not p.game.me.quest_done
    p = Play("TOP", "Darius", "Aatrox")
    p.see(["Plated Steelcaps"], ["Plated Steelcaps"])
    assert p.see([], [], after=100) == [] and not p.game.enemies[0].items  # sold: they have no slot for boots


@pytest.mark.parametrize("boots, back, after", [
    ("Berserker's Greaves", 770, 200), ("Boots", 210, 200),  # sold
    ("Berserker's Greaves", 1100, 10), ("Boots", 300, 10),  # the purchase was undone
])
def test_sold_or_undone_is_not_the_quest(boots, back, after):
    p = Play()
    p.see([], gold=1200)
    p.see([boots], gold=100)
    assert p.see([], gold=100 + back + 4, after=after) == [] and not p.game.me.quest_done


def test_sold_for_another_item_at_once():
    p = Play()
    p.see(["Berserker's Greaves"], gold=1000)
    assert p.see([SWORD], gold=1000 + 770 - 350) == [SWORD]


def test_an_enemy_who_undoes_the_purchase():
    p = Play()
    p.see([], ["Phage"])
    p.see([], ["Phage", "Boots"])
    p.see([], ["Phage"], after=10)
    assert p.names(p.game.enemies[0]) == ["Phage"]


def test_bought_into_the_quest_slot():
    """It's never in the list. But the gold is gone, and so are the parts."""
    p = Play()
    p.see(["Kraken Slayer", "Boots", DAGGER, DAGGER], gold=300)
    p.see(["Kraken Slayer", DAGGER, DAGGER], gold=420, after=200)  # the quest is done
    assert "Boots" in p.names(p.game.me)
    price = ITEMS.cost(ITEM["Berserker's Greaves"], [ITEM["Boots"], ITEM[DAGGER], ITEM[DAGGER]])
    assert p.see(["Kraken Slayer"], gold=420 + 30 - price) == ["Kraken Slayer", "Berserker's Greaves"]
    p = Play()  # from nothing, at once
    p.see(["Kraken Slayer"], gold=1300)
    assert p.see(["Kraken Slayer"], gold=1300 - 1250 + 10) == ["Kraken Slayer", "Mercury's Treads"] and p.game.me.quest_done


def test_boots_that_cost_the_same_arent_guessed():
    p = Play()
    p.see(["Kraken Slayer"], gold=1300)
    assert p.see(["Kraken Slayer"], gold=200) == ["Kraken Slayer"] and p.game.me.quest_done  # some boots for 1,100
    assert ANY_BOOTS in p.boots.known.values()


@pytest.mark.parametrize("mine, now, paid", [
    ([], [SWORD], 350), ([SWORD], [SWORD], 50), ([SWORD], [SWORD], 500), ([SWORD], [SWORD, POTION], 50), ([SWORD, SWORD], ["Phage"], 0),
    (["Kraken Slayer"], ["Kraken Slayer"], 1700),
])
def test_other_purchases_are_no_boots(mine, now, paid):
    p = Play()
    p.see(mine, gold=2000)
    p.see(now, gold=2000 - paid)
    assert not p.game.me.quest_done


def test_back_in_a_normal_slot_counts_most():
    p = Play()
    p.see(["Boots"])
    p.boots.say()
    assert p.see(["Boots"]) == ["Boots"] and not p.game.me.quest_done
    p.boots.say()
    assert p.see([], after=200) == ["Boots"]


def test_a_lost_connection_adds_nothing_twice():
    from dataclasses import replace
    p = Play()
    p.see(["Berserker's Greaves"])
    p.see([], gold=520, after=200)
    lost = replace(p.game, lost=True)
    p.boots.follow(lost, ITEMS)
    assert p.names(lost.me) == ["Berserker's Greaves"] and p.see([], gold=530) == ["Berserker's Greaves"]


# ---- what follows from it

JINX = Overview([], [ITEM[i] for i in ("Kraken Slayer", "Berserker's Greaves", "Infinity Edge")], 10_000, [
    [(ITEM[i], 520, 1000) for i in names] for names in (("Runaan's Hurricane", "Lord Dominik's Regards"), ("Bloodthirster", "Guardian Angel"), ("Mercurial Scimitar",))], 30_000)
LEGENDARY = ("Kraken Slayer", "Infinity Edge", "Runaan's Hurricane", "Lord Dominik's Regards", "Bloodthirster")


def build(*items, **kw):
    s = Situation(Fighter(CHAMP["Jinx"], [ITEM[i] for i in items]), Lane.ADC, [Fighter(CHAMP["Lulu"])], [Fighter(CHAMP[n]) for n in ("Zed", "Ahri", "Leona")],
                  800, 1500.0, **kw)
    return s, suggest(s, ITEMS, [], JINX)


def test_six_items_and_boots():
    _s, before = build(*LEGENDARY[:2], "Berserker's Greaves")
    _s, after = build(*LEGENDARY[:2], "Berserker's Greaves", quest_done=True)
    assert len(before.rows) == 6 and len(after.rows) == 7 and sum(r.item.boots for r in after.rows) == 1
    _s, last = build(*LEGENDARY, "Berserker's Greaves", quest_done=True)
    assert last.next and not last.next.boots  # there's still room for one


def test_boots_of_an_unknown_kind_arent_suggested_again():
    s, b = build(*LEGENDARY[:2], quest_done=True)
    assert b.some_boots and not any(r.item.boots for r in b.rows) and len(b.rows) == 6
    s, b = build(*LEGENDARY[:2], "Boots", quest_done=True)  # these can still become better ones
    assert not b.some_boots and any(r.item.boots and not r.owned for r in b.rows)


def test_no_tip_about_missing_boots_at_the_bot():
    s, b = build("Kraken Slayer", my_runes=(1,))
    assert _boots(s, b, ITEMS) is None
    s.lane = Lane.MID
    assert _boots(s, b, ITEMS)


def test_missing_boots_dont_put_you_behind():
    def player(*items, lane=Lane.ADC):
        return GamePlayer("jinx", lane, [ITEM[i] for i in items], level=9)
    mine, theirs = ("Kraken Slayer",), ("Kraken Slayer", "Berserker's Greaves")
    assert is_behind(player(*mine), player(*theirs), 0, ITEMS) is None
    assert is_behind(player(*mine, lane=Lane.TOP), player(*theirs, lane=Lane.TOP), 0, ITEMS)


# ---- on the screen

pytest.importorskip("tkinter")
from test_sheet import app, root, settle, visible  # noqa: E402, F401 (fixtures)


def test_a_bot_lane_game_on_the_screen(app):  # noqa: F811
    s = app.live

    def play(items, gold, seconds):
        s.q.put(("game", read_game(game_data("Jinx", [("Darius", "TOP", []), ("Jinx", "BOTTOM", items), ("Lulu", "UTILITY", [])],
                                             [("Aatrox", "TOP", []), ("Kai'Sa", "BOTTOM", []), ("Leona", "UTILITY", [])], gold, seconds)), time.perf_counter()))
        settle(app, lambda: s.game and s.game.seconds == seconds)

    def todo():
        b = s.build(s.situation())
        return [r.item for r in b.rows if not r.owned]
    s.q.put(("phase", "InProgress", 0.0))
    play(["Kraken Slayer", "Berserker's Greaves"], 100, 700)
    settle(app, lambda: "What to build" in visible(app) and s.builds.items and s.builds.ready(222))
    play(["Kraken Slayer", "Berserker's Greaves"], 150, 720)
    assert not any(i.boots for i in todo()) and "I have boots" not in visible(app)
    play(["Kraken Slayer"], 450, 800)
    assert s.game.me.quest_done and not any(i.boots for i in todo()) and "I have boots" not in visible(app)
    # started in the middle of a game: it can't know
    s.quest_boots = QuestBoots()
    play(["Kraken Slayer"], 500, 900)
    if any(i.boots for i in todo()):
        assert "I have boots" in visible(app)
        s.have_boots()
        app.live_screen.redraw()
        assert "I have boots" not in visible(app) and "and boots" in visible(app) and not any(i.boots for i in todo())
        play(["Kraken Slayer", "Long Sword"], 150, 930)
        assert not any(i.boots for i in todo())
    else:
        pytest.fail("the boots should be missing here")
