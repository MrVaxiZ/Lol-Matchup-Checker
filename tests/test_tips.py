"""Tips during the game: only what's certain, the most important first, and never again what you threw away."""

import re
from pathlib import Path

from fake_builds import CHAMP, ITEM, ITEMS_RAW, ROLE_KEY, RUNE, game_data, overview, probuilds_page
from lol_matchup_checker import tips
from lol_matchup_checker.builds import HEALERS, Fighter, Items, Situation, read_overview, read_probuilds, suggest
from lol_matchup_checker.data import Lane
from lol_matchup_checker.ingame import read_game
from lol_matchup_checker.tips import IMPORTANT, INFO, USEFUL, Tip

ITEMS = Items(ITEMS_RAW)
DARIUS = read_probuilds(probuilds_page("Darius"), ITEMS), read_overview(overview("Darius", ROLE_KEY["Darius"]), Lane.TOP, "17")
NORMAL = ["Garen", "Zed", "Ahri", "Jinx", "Thresh"]


def ids(*names):
    return [ITEM[n] for n in names]


def play(enemies=NORMAL, mine=("Boots",), bought=None, ally=(), seconds=700.0, gold=500, runes=("Conqueror", "Triumph"), full=False, me="Darius", lane=Lane.TOP):
    s = Situation(Fighter(CHAMP[me], ids(*mine)), lane, [Fighter(CHAMP["Lee Sin"], ids(*ally)), Fighter(CHAMP["Ornn"])],
                  [Fighter(CHAMP[n], ids(*(bought or {}).get(n, ()))) for n in enemies], gold, seconds, my_runes=tuple(RUNE[x] for x in runes), full=full)
    return s, suggest(s, ITEMS, *DARIUS)


def told(thrown_away=(), **kw) -> dict[str, Tip]:
    return {t.kind: t for t in tips.tips(*play(**kw), ITEMS, thrown_away)}


def test_nothing_to_say_in_a_normal_game():
    assert told() == {}


def test_healing():
    team = ["Aatrox", "Zed", "Ahri", "Jinx", "Soraka"]
    tip = told(enemies=team)["healing"]
    assert (tip.group, tip.title) == (IMPORTANT, "Nobody cuts the healing of Aatrox and Soraka.")
    assert tip.more == "Bramble Vest cuts it for 800 gold, part of Thornmail." and tip.item.name == "Bramble Vest"
    assert told(enemies=team, mine=["Boots", "Bramble Vest"])["cut"].title == "You already cut the healing of Aatrox and Soraka."
    cut = told(enemies=team, ally=["Executioner's Calling"])
    assert cut["cut"].title == "Lee Sin already cuts the healing of Aatrox and Soraka." and cut["cut"].group == INFO and "healing" not in cut
    s, build = play(enemies=team)
    build.rows = [r for r in build.rows if "wounds" not in r.item.does]
    tip = next(t for t in tips.tips(s, build, ITEMS) if t.kind == "healing")
    assert tip.group == INFO and "ask a teammate" in tip.more  # nothing you could do yourself


def test_your_own_healing():
    tip = told(mine=["Boots", "Bloodthirster"], bought={"Garen": ["Bramble Vest"]})["your_healing"]
    assert tip.title == "Don't count on your healing against Garen."
    assert "your_healing" not in told(bought={"Garen": ["Bramble Vest"]})  # you don't heal with anything


def test_boots():
    assert told(mine=())["boots"].title == "11 minutes in, and you have no boots yet."
    for kw in ({"seconds": 500}, {"mine": ["Boots"]}, {"mine": ["Mercury's Treads"]}, {"runes": ("Conqueror", "Magical Footwear")},  # can't buy any
               {"runes": ()}):  # not known: could be that
        assert "boots" not in told(**{"mine": (), **kw})


def test_elixir_when_the_build_is_done():
    done = [r.item.name for r in play()[1].rows]
    tip = told(mine=done, gold=600)["elixir"]
    assert tip.title == "Your build is done: buy an elixir." and tip.more.startswith("Elixir of ") and "500 gold" in tip.more
    assert "elixir" not in told(mine=done, gold=400) and "elixir" not in told(mine=[*done, "Elixir of Iron"], gold=600)


def test_who_is_far_ahead():
    big = {"Zed": ["Black Cleaver", "Bastionbreaker"], "Garen": ["Phage"]}
    tip = told(bought=big)["ahead"]
    assert (tip.group, tip.title, tip.who) == (IMPORTANT, "Zed is far ahead: get armor first.", "Zed")
    assert "Zed's items are worth" in tip.why
    part = tip.item
    assert part.stats[2] >= 20 and not part.boots and tip.more.startswith(f"{part.name} gives {part.stats[2]:.0f} for {part.total:,} gold")
    assert told(mine=["Boots", part.name], bought=big)["ahead"].title == "Zed is far ahead: armor helps most."  # you have that part already
    assert "ahead" not in told(bought={**big, "Ahri": ["Rabadon's Deathcap", "Zhonya's Hourglass"]})  # not alone
    s, build = play(bought=big)
    build.behind = type("B", (), {"champ": CHAMP["Zed"]})()
    assert tips.tips(s, build, ITEMS) == []  # that's said already


def test_what_to_do_about_items_that_save_them():
    found = told(bought={"Zed": ["Guardian Angel"], "Ahri": ["Zhonya's Hourglass"], "Jinx": ["Edge of Night"]})
    assert found["survive"].title == "Zed and Ahri can survive a kill: save an ability."
    assert found["survive"].more == "Zed: Guardian Angel, Ahri: Zhonya's Hourglass"
    assert (found["shield"].title, found["shield"].more) == ("Jinx can block an ability: use a small one first.", "With Edge of Night.")


def test_mostly_one_kind():
    mages = ["Ahri", "Annie", "Lux", "Jinx", "Morgana"]
    tip = told(enemies=mages)["damage"]
    assert (tip.group, tip.title) == (IMPORTANT, "4 of 5 enemies deal mostly AP: get magic resist.")
    s, build = play(enemies=mages)
    build.rows = [r for r in build.rows if r.item.stats[3] < 20]
    tip = next(t for t in tips.tips(s, build, ITEMS) if t.kind == "damage")
    assert tip.group == INFO and "no magic resist in this build" in tip.more


def test_they_buy_armor_against_you():
    armor = {"Garen": ["Chain Vest"], "Zed": ["Warden's Mail"], "Ahri": ["Zhonya's Hourglass"]}

    def against(mine=("Boots", "Black Cleaver"), bought=armor, own="Lord Dominik's Regards"):
        s, build = play(mine=mine, bought=bought)
        row = build.rows[-1]
        row.item, row.owned = ITEMS.by_id[ITEM[own]], False
        build.rows = [r for r in build.rows if r is row or "armor_pen" not in r.item.does]
        return next((t for t in tips.tips(s, build, ITEMS) if t.kind == "against"), None)
    tip = against(mine=("Boots", "Stridebreaker"))
    assert (tip.group, tip.title) == (IMPORTANT, "3 of them have bought armor: get Last Whisper.")
    assert tip.more == "It cuts through that for 1,450 gold, part of Lord Dominik's Regards."
    assert not against(mine=("Boots", "Stridebreaker", "Last Whisper"))
    assert not against(mine=("Boots", "Stridebreaker"), bought={"Garen": ["Chain Vest"], "Zed": ["Warden's Mail"], "Ahri": ["Cloth Armor"]})
    assert not against(mine=("Boots", "Stridebreaker"), own="Sterak's Gage")  # nothing against armor in the build


def test_full_inventory():
    mine = ["Doran's Shield", "Boots"]
    tip = told(mine=mine, gold=2000, full=True)["full"]
    assert tip.title == "Your inventory is full: sell Doran's Shield."
    assert tip.more.startswith(f"You get {ITEMS_RAW['data'][str(ITEM['Doran' + chr(39) + 's Shield'])]['gold']['sell']} gold back and can buy ")
    assert "full" not in told(mine=mine, gold=2000) and "full" not in told(mine=["Boots"], gold=2000, full=True)
    assert "full" not in told(mine=mine, gold=0, full=True)  # nothing you could buy anyway
    s, build = play(mine=mine)
    part = tips._parts(build.next, ITEMS)[0].name
    assert "full" not in told(mine=[*mine, part], gold=5000, full=True)  # the next item takes that one's place


def test_full_is_read_from_the_six_slots():
    def full(slots, who="Darius"):
        raw = game_data("Darius", [("Darius", "TOP", ["Boots"] * len(slots))], [("Zed", "MIDDLE", ["Boots"] * 6)])
        for item, slot in zip(raw["allPlayers"][0]["items"], slots):
            item["slot"] = slot
        game = read_game(raw)
        return game.me.full, game.enemies[0].full
    assert full(range(6)) == full(range(7)) == (True, False)  # only worked out for you
    assert full(range(5)) == full((0, 1, 2, 3, 4, 6)) == (False, False)  # 6 is the trinket


def test_swap_a_used_guardian_angel():
    done = [r.item.name for r in play()[1].rows]
    full = [*(n for n in done if n != done[-1]), "Guardian Angel"]
    s, build = play(mine=full, gold=5000)
    other = build.instead
    assert build.next is None and other.finished and not other.boots and other.name not in full
    assert [r.item.name for r in build.rows] == [r.item.name for r in play(mine=full, gold=0)[1].rows] and len(build.rows) == 6  # still the same build
    price = other.total - 1280  # you only get 40% back for a Guardian Angel
    tip = told(mine=full, gold=price)["guardian"]
    assert tip.title == f"Guardian Angel used? Swap it for {other.name}." and f"{price:,} gold" in tip.more and tip.group == USEFUL
    assert f"{3200 - other.sell:,} gold more" in tip.why
    assert "guardian" not in told(mine=full, gold=price - 1)
    assert "guardian" not in told(mine=full[1:], gold=9000)  # finish the build first
    assert "guardian" not in told(mine=done, gold=9000)  # you have none


def test_ultimates_that_hold_you():
    team = ["Garen", "Warwick", "Malzahar", "Jinx", "Thresh"]
    tip = told(enemies=team)["hold"]
    assert tip.title == "Warwick and Malzahar can hold you: Quicksilver Sash frees you." and "1,300 gold" in tip.more and tip.group == USEFUL
    for kw in ({"seconds": 100}, {"mine": ["Boots", "Quicksilver Sash"]}, {"me": "Olaf"}, {"me": "Ahri"}, {"me": "Ornn"}, {"lane": Lane.SUP}):
        assert "hold" not in told(enemies=team, **kw), kw


def test_stacks():
    tip = told(bought={"Ahri": ["Mejai's Soulstealer"]})["stacks"]
    assert tip.title == "Go for Ahri: dying costs up to 50 ability power." and "10 stacks" in tip.more  # from Riot's item text
    assert ITEMS.by_id[ITEM["Dark Seal"]].at_risk == (5, 4) and "stacks" not in told(bought={"Ahri": ["Dark Seal"]})


def test_control_wards():
    found = told(enemies=["Shaco", "Evelynn", "Akali", "Twitch", "Thresh"])
    assert found["camouflage"].title == "Control wards reveal Evelynn and Twitch." and "75 gold" in found["camouflage"].more
    assert found["invisible"].title == "Control wards don't reveal Shaco and Akali." and found["invisible"].group == INFO


def test_every_champion_is_called_like_riot_does():
    """A name with a typo would never be found."""
    known = {c["id"] for c in CHAMP.values()}
    everyone = tips.CAMOUFLAGED | tips.INVISIBLE | tips.HOLDERS | tips.FREE_THEMSELVES
    assert not tips.CAMOUFLAGED & tips.INVISIBLE
    assert len(known) > 100 and everyone <= known, everyone - known
    assert HEALERS <= known


def test_the_important_ones_come_first():
    kw = {"enemies": ["Shaco", "Evelynn", "Ahri", "Aatrox", "Soraka"], "mine": (), "bought": {"Ahri": ["Zhonya's Hourglass"]}}
    found = tips.tips(*play(**kw), ITEMS)
    assert [t.group for t in found] == sorted(t.group for t in found) and {t.group for t in found} == {IMPORTANT, USEFUL, INFO}
    assert {t.kind for t in found} <= tips.KINDS.keys()
    kinds = [t.kind for t in found]
    assert [t.kind for t in tips.tips(*play(**kw), ITEMS, ["boots", "invisible"])] == [k for k in kinds if k not in ("boots", "invisible")]


def test_what_is_left_out_if_there_are_many():
    def some(*groups):
        return [Tip(str(n), g, f"tip {n}") for n, g in enumerate(groups)]
    few = some(IMPORTANT, USEFUL, INFO, INFO)
    assert tips.fitting(few, 6) == few and tips.fitting(few, 3) == few[:3] and tips.fitting(few, 0) == []
    many = some(IMPORTANT, IMPORTANT, USEFUL, USEFUL, INFO)
    assert tips.fitting(many, 6) == many[:4]  # enough useful ones: no need for the rest
    assert tips.fitting(many, 2) == many[:2]


def test_every_kind_has_a_name_in_the_garbage_bin():
    made = set(re.findall(r'Tip\("(\w+)"', Path(tips.__file__).read_text(encoding="utf-8")))
    assert made == tips.KINDS.keys()
