"""What to build: reading the sources, fitting items to both teams, and following the running game.
Uses Riot's real item and champion lists (patch 16.24); the pro games are made up (fake_builds.py)."""

import json
import random
import time
from dataclasses import replace

from pathlib import Path

import pytest

from lol_matchup_checker import ingame
from lol_matchup_checker.builds import (champion_of, labels, Behind, BuildData, Fighter, Items, Situation, is_behind, damage_mix, read_abilities, read_damage, read_overview, read_probuilds, read_teams,
                                        suggest)
from lol_matchup_checker.data import Lane
from lol_matchup_checker.deeplol import Account, People
from lol_matchup_checker.live import LiveData
from lol_matchup_checker.runes import Runes, Setup, advise, read_mid, tidy

from fake_builds import (ABILITIES_RAW, CHAMP, CHAMPIONS, DEALT, ITEM, ITEMS_RAW, ROLE_KEY, RUNE, RUNES_RAW, FakeDeepLol, mid_page, FakeGame, game_data, lolalytics_page, overview, page, probuilds_page,
                         with_builds)
from fake_ugg import make_fetch

ITEMS, RUNES = Items(ITEMS_RAW), Runes(RUNES_RAW)
SURGE, CONQUEROR = RUNE["Stormraider's Surge"], RUNE["Conqueror"]
LANE = {"Darius": Lane.TOP, "Jinx": Lane.ADC, "Ahri": Lane.MID}


def fighter(name, *items):
    return Fighter(CHAMP[name], [ITEM[i] for i in items])


def build(me, enemies, mine=(), allies=("Jarvan IV", "Thresh"), gold=None, seconds=600.0, pro=True, players=True):
    s = Situation(fighter(me, *mine), LANE[me], [fighter(a) if isinstance(a, str) else fighter(*a) for a in allies],
                  [fighter(e) if isinstance(e, str) else fighter(*e) for e in enemies], gold, seconds)
    return suggest(s, ITEMS, read_probuilds(probuilds_page(me), ITEMS) if pro else [],
                   read_overview(overview(me, ROLE_KEY[me]), LANE[me], "17") if players else None)


def names(b):
    return [r.item.name for r in b.rows]


PHYSICAL = ("Aatrox", "Zed", "Lee Sin", "Caitlyn", "Pyke")
MAGIC = ("Vladimir", "Syndra", "Lillia", "Ezreal", "Lulu")
TANKS = ("Sion", "Sejuani", "Orianna", "Kog'Maw", "Leona")


# ---------------------------------------------------------------- reading the sources

def test_items():
    def item(name):
        return ITEMS.by_id[ITEM[name]]
    assert item("Trinity Force").finished and item("Berserker's Greaves").finished and item("Berserker's Greaves").boots
    assert not any(item(n).finished for n in ("Phage", "Boots", "Health Potion", "World Atlas", "Needlessly Large Rod", "Muramana"))
    # upgraded forms count as the item you buy; Riot doesn't mark Gunmetal Greaves as boots
    for upgraded, bought in (("Armored Advance", "Plated Steelcaps"), ("Gunmetal Greaves", "Berserker's Greaves"), ("Muramana", "Manamune")):
        assert ITEMS.bought(ITEM[upgraded]).name == bought
    assert "wounds" in item("Mortal Reminder").does and "stops_crits" in item("Randuin's Omen").does
    assert "cuts_shields" in item("Serpent's Fang").does and "magic_pen" in item("Void Staff").does


def test_costs():
    ie, parts = ITEM["Infinity Edge"], [ITEM["B. F. Sword"], ITEM["Long Sword"]]
    full = ITEMS.by_id[ie].total
    assert ITEMS.cost(ie, []) == full
    assert ITEMS.cost(ie, list(parts)) == full - 1300  # nothing in it is made from a Long Sword
    assert ITEMS.buy_now(ie, full, []) == [ie]
    assert ITEMS.buy_now(ie, 100, []) == []
    bought = ITEMS.buy_now(ie, 1700, [])
    assert 0 < sum(ITEMS.by_id[i].total for i in bought) <= 1700


def test_probuilds_page():
    games = read_probuilds(probuilds_page("Darius"), ITEMS)
    assert len(games) == 45
    assert {g.versus for g in games} == {CHAMP[n]["key"] for n in ("Aatrox", "Vladimir", "Yorick", "Ornn")}
    assert ITEM["Stridebreaker"] in {i for g in games for i in g.items} and all(len(g.items) <= 7 for g in games)
    # the same games if the pictures' addresses or their descriptions change, or the times disappear
    text = probuilds_page("Darius")
    assert read_probuilds(text.replace("/img/item/", "/x/"), ITEMS) == games
    assert read_probuilds(text.replace("h ago", "<!-- -->h ago").replace("d ago", "<!-- -->d ago"), ITEMS) == games
    untimed = read_probuilds(text.replace(" ago", ""), ITEMS)
    assert [(g.versus, g.items) for g in untimed] == [(g.versus, g.items) for g in games]
    # who played it, with which keystone
    styled = read_probuilds(probuilds_page("Darius", styles=True), ITEMS, RUNES)
    assert {g.keystone for g in styled} == {RUNE["Conqueror"], RUNE["Stormraider's Surge"]}
    assert sum(g.player == "Adam" for g in styled) >= 4 and styled[0].items == read_probuilds(probuilds_page("Darius", styles=True), ITEMS)[0].items
    assert read_probuilds("<html><title>Just a moment...</title></html>", ITEMS) == []


def test_overview_prefers_your_rank_unless_empty():
    raw = overview("Darius")
    raw["12"]["12"] = {"4": [[*raw["12"]["17"]["4"][0]], "x"]}
    raw["12"]["12"]["4"][0][6] = [10, 25]  # 25 games in Iron
    assert read_overview(raw, Lane.TOP, "12").games == 20000
    assert read_overview(raw, Lane.JG, "17") is None
    for odd in (None, [], {}, {"12": None}, {"12": {"17": {"4": [[]]}}}):
        assert read_overview(odd, Lane.TOP, "17") is None


# ---------------------------------------------------------------- fitting it to the game

def test_armor_or_magic_resist():
    physical, magic = build("Darius", PHYSICAL), build("Darius", MAGIC)
    assert "Plated Steelcaps" in names(physical) and "Mercury's Treads" in names(magic)
    armor = lambda b: sum(r.item.stats[2] for r in b.rows)  # noqa: E731
    resist = lambda b: sum(r.item.stats[3] for r in b.rows)  # noqa: E731
    assert armor(physical) > armor(magic) and resist(magic) > resist(physical)
    assert any("against physical damage" in w for r in physical.rows for w in r.why)
    assert names(physical)[0] == names(magic)[0] == "Stridebreaker"  # the first item is the champion's, not the enemies'


def test_what_they_buy_counts():
    before = build("Jinx", ("Sion", "Sejuani", "Ahri", "Kai'Sa", "Soraka"))
    ap = read_teams(Situation(fighter("Jinx"), Lane.ADC, [], [fighter("Kai'Sa")]), ITEMS).physical
    bought = read_teams(Situation(fighter("Jinx"), Lane.ADC, [], [fighter("Kai'Sa", "Nashor's Tooth", "Rabadon's Deathcap")]), ITEMS).physical
    assert bought < ap  # Kai'Sa going AP
    assert {"Lord Dominik's Regards", "Mortal Reminder"} & set(names(before))


def test_healing():
    healers = ("Soraka", "Aatrox", "Vladimir", "Kai'Sa", "Sejuani")
    b = build("Jinx", healers)
    row = next(r for r in b.rows if r.item.name == "Mortal Reminder")
    assert any("cuts the healing of" in w for w in row.why)
    covered = build("Jinx", healers, allies=(("Jarvan IV", "Thornmail"), "Thresh"))
    assert covered.teams.we_have_wounds == "Jarvan IV"
    assert not any("healing" in w for r in covered.rows for w in r.why)  # one is enough


def test_your_own_team():
    lonely = build("Jinx", PHYSICAL, allies=("Riven", "Lee Sin", "Zed", "Lulu"))
    assert lonely.teams.we_lack == "magic" and not lonely.teams.we_have_tank
    assert any("hardly any magic damage" in w for r in lonely.rows for w in r.why)


def test_owned_items_and_next_step():
    b = build("Jinx", TANKS, mine=("Yun Tal Wildarrows", "Gunmetal Greaves", "Infinity Edge", "Long Sword"), gold=1500)
    assert names(b)[:3] == ["Yun Tal Wildarrows", "Berserker's Greaves", "Infinity Edge"] and all(r.owned for r in b.rows[:3])
    assert b.next is b.rows[3].item and b.missing_gold == ITEMS.cost(b.next.id, [ITEM["Long Sword"]]) - 1500 and b.buy_now
    assert not b.start
    start = build("Jinx", TANKS, gold=500, seconds=10)
    assert [i.name for i in start.start] == ["Doran's Blade", "Health Potion"]
    # two big rods: Rabadon's is nearly done, so finish it
    assert build("Ahri", TANKS, mine=("Malignance", "Sorcerer's Shoes", "Needlessly Large Rod", "Needlessly Large Rod"), gold=900).next.name == "Rabadon's Deathcap"


def test_one_source_is_enough():
    assert len(build("Darius", TANKS, pro=False).rows) == 6
    assert len(build("Darius", TANKS, players=False).rows) == 6
    assert build("Darius", TANKS, pro=False, players=False) is None


def test_always_a_possible_build():
    """Whatever the teams and items are: six different items at most, one pair of boots, nothing the game forbids."""
    rnd = random.Random(1)
    finished = [i.name for i in ITEMS.by_id.values() if i.finished]
    for _ in range(300):
        me = rnd.choice(["Darius", "Jinx", "Ahri"])
        enemies = [(c["name"], *rnd.sample(finished, rnd.randint(0, 4))) for c in rnd.sample(CHAMPIONS, 5)]
        b = build(me, enemies, allies=[c["name"] for c in rnd.sample(CHAMPIONS, 4)], gold=rnd.randint(0, 4000))
        ids = [r.item.id for r in b.rows]
        groups = [g for r in b.rows for g in r.item.groups]
        assert len(ids) == len(set(ids)) == 6 and len(groups) == len(set(groups)), names(b)
        assert not {"Luden's Echo", "Malignance"} <= set(names(b))  # pros never buy both
        assert 0 <= b.teams.physical <= 1


# ---------------------------------------------------------------- loading

@pytest.fixture
def data(tmp_path):
    live = LiveData({c["key"]: c["name"] for c in CHAMPIONS}, "16.24.1", fetch=with_builds(make_fetch()), cache_dir=tmp_path / "live")
    yield live
    live.close()


def wait(done):
    deadline = time.time() + 5
    while not done() and time.time() < deadline:
        time.sleep(0.01)
    assert done()


def test_loads_once_then_from_disk(data):
    urls = []
    get = lambda url: (urls.append(url), page(url))[1]  # noqa: E731
    b, cid = BuildData(data, CHAMPIONS, page=get), CHAMP["Darius"]["key"]
    s = Situation(fighter("Darius"), Lane.TOP, [], [fighter(n) for n in TANKS])
    b.prefetch(cid)
    wait(lambda: b.ready(cid) and cid in b.mid)
    first = b.suggest(s)
    assert first.pro_games >= 8 and sorted(urls) == ["https://mid.gg/champion/Darius", "https://probuilds.net/champions/details/Darius"]
    again = LiveData(data.names_by_id, "16.24.1", fetch=lambda url: pytest.fail(url), cache_dir=data.dir)
    b2 = BuildData(again, CHAMPIONS, page=lambda url: pytest.fail(url))
    b2.prefetch(cid)
    wait(lambda: b2.ready(cid) and cid in b2.mid)
    assert names(b2.suggest(s)) == names(first)
    assert b2.advice(cid, Lane.TOP) == b.advice(cid, Lane.TOP) and b2.advice(cid, Lane.TOP)
    again.close()


def test_probuilds_down(data):
    calls = []

    def blocked(url):
        calls.append(url)
        raise OSError("403")
    b, cid = BuildData(data, CHAMPIONS, page=blocked), CHAMP["Darius"]["key"]
    for _ in range(5):  # asked for again on every redraw: must not hammer the site
        b.prefetch(cid)
        wait(lambda: b.ready(cid) and len(b.failed) == 2)  # MID.GG may answer after ProBuilds
    assert len(calls) == 2 and {"ProBuilds", "MID.GG"} >= set(b.failed) and "ProBuilds" in b.failed
    build_ = b.suggest(Situation(fighter("Darius"), Lane.TOP, [], []))
    assert build_.pro_games == 0 and len(build_.rows) == 6


# ---------------------------------------------------------------- runes, and building like one player

def test_mid_gg_streamer():
    found = read_mid(mid_page("/streamer/raidergo/Darius"), RUNES, ITEMS)
    first, second = found.setups
    assert (first.games, first.total, first.win_rate) == (195, 229, 58) and (second.games, second.win_rate) == (26, 65)
    assert [RUNES.by_id[r].name for r in first.runes] == ["Stormraider's Surge", "Nimbus Cloak", "Celerity", "Gathering Storm",
                                                          "Triumph", "Legend: Alacrity"]
    assert [ITEMS.by_id[i].name for i in second.items] == ["Stridebreaker", "Death's Dance"]
    curly = mid_page("/streamer/raidergo/Darius").replace("'s", "\u2019s")
    assert read_mid(curly, RUNES, ITEMS).setups == found.setups
    assert [s.games for s in read_mid(mid_page("/streamer/agurin/Elise"), RUNES, ITEMS).setups] == [149, 28]  # same keystone twice


def test_mid_gg_champion():
    found = read_mid(mid_page("/champion/Darius"), RUNES, ITEMS)
    assert [(s.lane, s.games) for s in found.setups] == [("top", 52161), ("jungle", 9482)]
    # not the videos, no "RaiderGO avatar", and not who has just a few games and no page about it (Broxah: 4, Sponge: 1)
    assert found.players == [("euwxyz", "EUWXYZ", 396), ("raidergo", "RaiderGO", 222)]
    assert read_mid("<html>Just a moment...</html>", RUNES, ITEMS).setups == []


def test_only_full_rune_pages():
    good = [8230, 8275, 8234, 8236, 9111, 9104]
    assert tidy([9104, 8236, 8230, 9111, 8275, 8234], RUNES) == good  # any order
    for bad in (good[:5], [], [8230, 8010, *good[2:]], [*good[:5], 8014, 8446], [*good[:4], 9101, 9111], [1, 2, 3, 4, 5, 6]):
        assert tidy(bad, RUNES) is None


@pytest.fixture
def loaded(data):
    def make(like=("", ""), page=page):
        b, cid = BuildData(data, CHAMPIONS, page=page), CHAMP["Darius"]["key"]
        b.prefetch(cid, like)
        wait(lambda: b.ready(cid, like[0]) and data._jobs[f"mid:{cid}"].done())
        return b, cid
    return make


def game(keystone=0, enemies=TANKS, mine=()):
    return Situation(fighter("Darius", *mine), Lane.TOP, [fighter("Lee Sin"), fighter("Ahri")], [fighter(n) for n in enemies], keystone=keystone)


def test_runes_most_pros_take(loaded):
    b, cid = loaded()
    advice = b.advice(cid, Lane.TOP)
    assert advice.page.keystone == SURGE and "of pros take this keystone" in advice.note
    (other, note), = advice.others
    assert other.keystone == CONQUEROR and other.shards == [5008, 5008, 5001] and "u.gg" in note


def test_items_go_with_the_runes(loaded):
    b, _cid = loaded()
    surge, conqueror = b.suggest(game(SURGE)), b.suggest(game(CONQUEROR))
    assert names(surge)[0] == "Youmuu's Ghostblade" and "Stridebreaker" not in names(surge)
    assert names(conqueror)[0] == "Stridebreaker" and "Youmuu's Ghostblade" not in names(conqueror)
    assert surge.keystone == SURGE and 0 < surge.pro_games < 45
    assert names(b.suggest(game())) == names(surge)  # still loading: the suggested page


def test_like_raidergo(loaded):
    like = ("mid:raidergo", "RaiderGO")
    b, cid = loaded(like)
    who = {p.name: p for p in b.players(cid)}
    assert (who["RaiderGO"].key, who["RaiderGO"].games, who["RaiderGO"].status) == ("mid:raidergo", 222, "Streamer")
    assert (who["Adam"].key, who["Adam"].status) == ("pro:Adam", "Pro") and "Broxah" not in who
    advice = b.advice(cid, Lane.TOP, like)
    assert advice.note == "RaiderGO: 195 of 229 games, 58% won" and advice.others[0][0].keystone == CONQUEROR
    for enemies in (TANKS, MAGIC, PHYSICAL):
        b1 = b.suggest(game(SURGE, enemies), like)
        core = [r.item.name for r in b1.rows if not r.item.boots][:3]
        assert core[0] == "Youmuu's Ghostblade" and b1.like == "RaiderGO"
        if enemies == MAGIC:  # an item with nothing but armor and health
            assert "Dead Man's Plate" not in names(b1) and (b1.left_out[0].name, b1.left_out[1]) == ("Dead Man's Plate", "4 of 5 enemies deal mostly AP")
        else:
            assert core == ["Youmuu's Ghostblade", "Dead Man's Plate", "Death's Dance"] and not b1.left_out
        assert sum(r.core_of == "RaiderGO" for r in b1.rows) == (2 if enemies == MAGIC else 3) and len(b1.rows) == 6
    assert names(b.suggest(game(SURGE, MAGIC), like)) != names(b.suggest(game(SURGE, PHYSICAL), like))  # the rest fits the teams
    assert names(b.suggest(game(CONQUEROR), like))[0] == "Stridebreaker"  # his other setup, if you took its keystone


def test_like_a_probuilds_player(loaded):
    b, cid = loaded(("pro:Adam", "Adam"))
    b1 = b.suggest(game(CONQUEROR), ("pro:Adam", "Adam"))
    assert names(b1)[0] == "Trinity Force" and names(b.suggest(game(CONQUEROR)))[0] == "Stridebreaker"
    assert any(r.core_of == "Adam" for r in b1.rows)
    assert b.advice(cid, Lane.TOP, ("pro:Adam", "Adam")).page.keystone == CONQUEROR


def test_player_without_games_here(loaded):
    b, cid = loaded(("mid:agurin", "Agurin"))
    b1 = b.suggest(game(SURGE), ("mid:agurin", "Agurin"))
    assert b1.like == "" and names(b1) == names(b.suggest(game(SURGE)))
    assert not b.failed  # there's just no such page


def test_mid_gg_down(loaded):
    def blocked(url):
        if "mid.gg" in url:
            raise OSError("403")
        return page(url)
    b, cid = loaded(("mid:raidergo", "RaiderGO"), page=blocked)
    assert "MID.GG" in b.failed and len(b.suggest(game(CONQUEROR), ("mid:raidergo", "RaiderGO")).rows) == 6
    assert b.advice(cid, Lane.TOP).page.keystone == CONQUEROR  # u.gg's is the only full page left


def test_nothing_known():
    assert advise(Lane.TOP) is None
    only = Setup([8230, 8275, 8234, 8236, 9111, 9104], games=10)
    assert advise(Lane.TOP, ugg=only, ugg_name="u.gg's Gold players").note == "from u.gg's Gold players, 10 games"


# ---------------------------------------------------------------- DeepLoL: any player's latest matches

KR = ("riot:KR:RaiderGO#R1GO", "RaiderGO")


@pytest.fixture
def deeplol(tmp_path):
    """(DeepLoL's stand-in, a function that starts the app's data with it, like the app does after a restart)"""
    site = FakeDeepLol()
    lives = []

    def start(now=0.0):
        live = LiveData({c["key"]: c["name"] for c in CHAMPIONS}, "16.24.1", fetch=with_builds(make_fetch(), site),
                        cache_dir=tmp_path / "live", clock=lambda: site.now + now)
        lives.append(live)
        return BuildData(live, CHAMPIONS, page=page)
    yield site, start
    for live in lives:
        live.close()


def of_players(site) -> list[str]:
    """The requests about a single player."""
    return [u for u in site.requests if "mastery_rank" not in u]


def loaded_like(b, like, champion="Darius"):
    cid = CHAMP[champion]["key"]
    b.prefetch(cid, like)
    wait(lambda: b.ready(cid, like[0]) or b.gave_up(cid, like[0]))
    return cid


def test_any_account(deeplol):
    site, start = deeplol
    b = start()
    cid = loaded_like(b, KR)
    first, second = b.setups[cid, KR[0]]
    assert (first.keystone, first.games, first.total) == (SURGE, 9, 12) and (second.keystone, second.games) == (CONQUEROR, 3)
    # in the order he bought them, which isn't the order they're listed in at the end of a match
    assert [ITEMS.by_id[i].name for i in first.items] == ["Youmuu's Ghostblade", "Death's Dance", "Dead Man's Plate"]
    advice = b.advice(cid, Lane.TOP, KR)
    assert advice.note.startswith("RaiderGO: 9 of the latest 12 games") and advice.page.shards == [5005, 5008, 5001]
    b1 = b.suggest(game(SURGE), KR)
    assert [r.item.name for r in b1.rows if r.core_of == "RaiderGO"] == ["Youmuu's Ghostblade", "Death's Dance", "Dead Man's Plate"]
    assert b1.own_shares and b1.rows[0].pro_share == 1.0  # in all nine of his games with these runes


def test_only_new_matches_are_downloaded(deeplol):
    site, start = deeplol
    loaded_like(start(), KR)
    details = [u for u in site.requests if "match-cached" in u]
    assert len(details) == 15  # his 12 Darius and 3 Kayle games
    site.requests.clear()
    loaded_like(start(now=60), KR)
    assert not of_players(site)  # asked a minute ago
    tag, games = site.accounts["KR", "RaiderGO#R1GO"]
    site.accounts["KR", "RaiderGO#R1GO"] = (tag, [games[0]] * 2 + games)  # he played two more
    b = start(now=3 * 3600)
    cid = loaded_like(b, KR)
    assert len([u for u in site.requests if "match-cached" in u]) == 2 and sum(s.games for s in b.setups[cid, KR[0]]) == 14


def test_one_account_is_read_once_for_all_champions(deeplol):
    site, start = deeplol
    b = start()
    loaded_like(b, KR)
    site.requests.clear()
    kayle = loaded_like(b, KR, "Kayle")
    assert not of_players(site) and len(b.own_games[kayle, KR[0]]) == 3
    elise = loaded_like(b, KR, "Elise")
    assert not of_players(site) and b.found_games(elise, KR[0]) is False and b.looked[elise, KR[0]] == 15


def test_looks_further_back_for_rare_champions(deeplol):
    site, start = deeplol
    games = site.accounts["KR", "RaiderGO#R1GO"][1]
    kayle = next(g for g in games if g[0] == "Kayle")
    site.add("KR", "main#1", None, [games[0]] * 45 + [kayle] * 15)
    b = start()
    loaded_like(b, ("riot:KR:main#1", "main"))
    assert len([u for u in site.requests if "match-cached" in u]) == 20  # plenty of Darius on the first page
    cid = loaded_like(b, ("riot:KR:main#1", "main"), "Kayle")
    assert len(b.own_games[cid, "riot:KR:main#1"]) == 15 and len([u for u in site.requests if "match-cached" in u]) == 60


def test_nobody_without_games_is_suggested(deeplol):
    _site, start = deeplol
    b = start()
    darius, elise, lee = (CHAMP[n]["key"] for n in ("Darius", "Elise", "Lee Sin"))
    b.typed = [list(KR)]
    b.prefetch_people()
    wait(lambda: len(b.streamers) == 4)
    loaded_like(b, KR)
    wait(lambda: darius in b.mid)
    assert {p.name for p in b.players(lee)} == {"Oner"}  # seen in 15 of RaiderGO's matches
    oner = b.players(lee)[0]
    assert (oner.key, oner.status, oner.team) == ("dl:Oner", "Pro", "T1") and "KR" in oner.servers and oner.games > 0
    names_ = [p.name for p in b.players(darius)]
    assert "Oner" not in names_ and "loltyler1" not in names_ and "Oner" in {p.name for p in b.not_seen_on(darius)}
    raider = [p for p in b.players(darius) if p.name == "RaiderGO"]
    assert [(p.key, p.shown, p.status) for p in raider] == [("mid:raidergo", "RaiderGO", "Streamer"), (KR[0], "RaiderGO#R1GO", "")]
    assert all(p.games > 0 for c in CHAMPIONS for p in b.players(c["key"]))
    # looked through his matches, and there's nothing: he's gone from the list even if some site counts a game
    b.people.known["oner"].champions[str(elise)] = 1
    assert "Oner" not in {p.name for p in b.players(elise)}  # once isn't playing it
    b.people.known["oner"].champions[str(elise)] = 9
    assert "Oner" in {p.name for p in b.players(elise)}
    loaded_like(b, ("dl:Oner", "Oner"), "Elise")
    assert "Oner" not in {p.name for p in b.players(elise)}


def test_names_saved_wrong_are_read_again(deeplol):
    _site, start = deeplol
    like = ("mid:raidergo", "RaiderGO")
    b = start()
    b.prefetch_people()
    cid = loaded_like(b, like)
    wait(lambda: b.streamers and cid in b.mid)
    assert ("euwxyz", "EUWXYZ") in b.streamers
    for file in ("streamers.json", f"mid3_{cid}.json"):  # what the first version saved
        path = b.live.dir / file
        text = path.read_text(encoding="utf-8")
        assert "EUWXYZ" in text
        path.write_text(text.replace("EUWXYZ", "EUWXYZ avatar"), encoding="utf-8")
    again = start(now=60)
    again.prefetch_people()
    loaded_like(again, like)
    wait(lambda: again.streamers and cid in again.mid)
    shown = {name for _slug, name in again.streamers} | {p.name for p in again.players(cid)}
    assert {"EUWXYZ", "RaiderGO"} <= shown and not any("avatar" in name for name in shown)


def test_only_the_right_account_gets_the_badge():
    p = People()
    p.add(("Oner", "Pro", "T1"), Account("KR", "oner acc", "KR1"))
    for people in (p, People({k: dict(vars(v)) for k, v in p.known.items()})):  # also after a restart
        assert people.owner("riot:KR:Oner Acc#kr1").status == "Pro" and people.who(Account("KR", "ONER acc", "KR1")).name == "Oner"
        assert people.owner("riot:EUW1:oner acc#KR1") is None and people.owner("riot:KR:Oner#123") is None


def test_the_list_of_pros_grows(deeplol):
    _site, start = deeplol
    b = start()
    loaded_like(b, KR)
    people = b.people.known
    assert people["oner"].status == "Pro" and people["oner"].team == "T1" and people["morttheus"].team == ""
    assert "raidergo" not in people  # DeepLoL doesn't know this account is his
    assert set(start().people.known) == set(people)  # after a restart


def test_a_known_pro_by_name(deeplol):
    site, start = deeplol
    b = start()
    assert b.deeplol.summoner(Account("KR", "JUGKING", "kr"))[1] == ("Canyon", "Pro", "GEN")
    cid = loaded_like(b, ("dl:Canyon", "Canyon"))
    assert b.setups[cid, "dl:Canyon"][0].keystone == CONQUEROR and b.suggest(game(CONQUEROR), ("dl:Canyon", "Canyon")).like == "Canyon"


def test_streamer_with_few_new_games_uses_the_summary(deeplol):
    _site, start = deeplol
    b = start()
    like = ("mid:agurin", "agurin")
    cid = loaded_like(b, like, "Elise")
    assert len(b.own_games[cid, like[0]]) == 4  # found through the account on his page
    assert [s.games for s in b.setups[cid, like[0]]] == [149, 28]


def test_pros_in_your_game(deeplol):
    _site, start = deeplol
    b = start()
    b.look_up(["EMPEROR AGURIN#ROYAL", "Nobody#EUW", "broken"], "EUW1")
    wait(lambda: b.tags)
    assert b.tags == {"emperor agurin#royal": ("Agurin", "Streamer")}


def test_saved_matches_are_used_while_the_site_is_down(deeplol):
    site, start = deeplol
    b = start()
    cid = loaded_like(b, KR)
    before = b.suggest(game(SURGE), KR)
    site.down = True
    later = start(now=3 * 86400)  # started again days later
    loaded_like(later, KR)
    after = later.suggest(game(SURGE), KR)
    assert after.like == "RaiderGO" and names(after) == names(before) and not later.failed
    assert len(later.own_games[cid, KR[0]]) == 12


def test_a_restart_keeps_what_was_read_about_players(deeplol):
    site, start = deeplol
    b = start()
    like = ("mid:raidergo", "RaiderGO")
    cid = loaded_like(b, KR)
    loaded_like(b, like)
    saved = {p.name for p in b.live.dir.glob("*.json")}
    old = b.live.dir / "m_1_1_17_122.json"
    old.write_text("{}")
    again = start(now=7 * 3600)  # the next day, say
    site.requests.clear()
    again.live.patch_ready().result()  # this is when files of old patches are cleared out
    assert not old.exists() and saved <= {p.name for p in again.live.dir.glob("*.json")}
    assert any(n.startswith("account_") for n in saved) and any(n.startswith("like_") for n in saved)
    loaded_like(again, KR)
    assert len(again.own_games[cid, KR[0]]) == 12 and not [u for u in site.requests if "match-cached" in u]


def test_deeplol_down_or_wrong_name(deeplol):
    site, start = deeplol
    typo = ("riot:EUW1:RaiderG0#oops", "RaiderG0")
    b = start()
    cid = loaded_like(b, typo)
    assert b.setups[cid, typo[0]] == [] and b.looked[cid, typo[0]] == 0 and not b.failed and b.suggest(game(SURGE), typo).like == ""
    site.down = True
    cid = loaded_like(b, KR)
    assert "DeepLoL" in b.failed and len(b.suggest(game(SURGE), KR).rows) == 6


def test_read_match_survives_anything():
    from lol_matchup_checker.deeplol import read_match, tagged
    raw = FakeDeepLol()("https://b2c-api-cdn.deeplol.gg/match/match-cached?match_id=RaiderGO%23R1GO_15&platform_id=KR")
    cid = CHAMP["Darius"]["key"]
    found = read_match(raw, "puu-RaiderGO")
    assert (found.champion, found.versus) == (cid, CHAMP["Aatrox"]["key"]) and read_match(raw, "nobody") is None
    for change in ({"map_id": 12}, {"queue_id": 450}, {"is_remake": True}):
        assert read_match({**raw, "match_basic_dict": {**raw["match_basic_dict"], **change}}, "puu-RaiderGO") is None
    for odd in (None, [], {}, {"participants_list": None}, {"participants_list": [{}], "match_basic_dict": {}}):
        assert read_match(odd, "x") is None and tagged(odd, "KR") == []


# ---------------------------------------------------------------- the running game

ALLIES = [("Darius", "TOP", ["Doran's Shield"]), ("Lee Sin", "JUNGLE", []), ("Ahri", "MIDDLE", []), ("Jinx", "BOTTOM", []), ("Thresh", "UTILITY", [])]
ENEMIES = [("Wukong", "TOP", ["Trinity Force"]), ("Sejuani", "JUNGLE", []), ("Zed", "MIDDLE", []), ("Kai'Sa", "BOTTOM", []), ("Leona", "UTILITY", [])]


def test_read_game():
    g = ingame.read_game(game_data("Darius", ALLIES, ENEMIES, gold=612.7, seconds=95))
    assert (g.me.champion, g.me.lane, g.me.items, g.gold, g.seconds) == ("darius", Lane.TOP, [ITEM["Doran's Shield"]], 612, 95)
    assert g.me.keystone == CONQUEROR
    assert g.enemies[0].champion == "monkeyking" and g.enemies[0].items == [ITEM["Trinity Force"]]  # not the translated name
    swapped = game_data("Zed", ENEMIES, ALLIES)
    assert ingame.read_game(swapped).me.champion == "zed"
    assert ingame.read_game(game_data("Darius", ALLIES, ENEMIES, map_number=12)) is None  # ARAM
    spectating = game_data("Darius", ALLIES, ENEMIES)
    spectating["activePlayer"] = {}
    for odd in (spectating, None, {}, [], {"httpStatus": 404}, {"gameData": None, "activePlayer": None}):
        assert ingame.read_game(odd) is None


def lane(mine, theirs, my_items=(), their_items=(), gold=500):
    """(you, your lane opponent, your gold) from (level, minions, kills, deaths)."""
    g = ingame.read_game(game_data("Darius", [("Darius", "TOP", list(my_items), mine), *ALLIES[1:]],
                                   [("Wukong", "TOP", list(their_items), theirs), *ENEMIES[1:]], gold, 600))
    return g.me, g.opponent, g.gold


def test_behind():
    even, dead = (8, 60, 1, 1), (6, 40, 0, 3)
    assert is_behind(*lane(even, even), ITEMS) is None
    assert is_behind(*lane(dead, (8, 70, 3, 0)), ITEMS) == (1500 - 500, 2)  # 1,530 by the score, but only 1,000 can be unspent
    assert is_behind(*lane(dead, (8, 70, 3, 0), ["Long Sword"], ["Phage", "Long Sword"]), ITEMS) == (1500, 2)
    assert is_behind(*lane((8, 70, 3, 0), dead), ITEMS) is None  # you're the one who's ahead
    # they've bought more than the score says (plates, bounties): that counts
    assert is_behind(*lane(even, even, ["Phage"], ["Trinity Force"]), ITEMS)[0] == round((ITEMS.worth([ITEM["Trinity Force"]]) - 1100 - 500) / 100) * 100
    assert is_behind(*lane(even, even, [], ["Trinity Force"], gold=3000), ITEMS) is None  # you just haven't shopped yet
    # a small gap doesn't start it, but doesn't end it either
    close = lane((8, 40, 1, 1), (8, 65, 1, 1))
    assert is_behind(*close, ITEMS) is None and is_behind(*close, ITEMS, was=True) == (500, 0)
    assert is_behind(*lane(even, even), ITEMS, was=True) is None


def test_opponent_is_who_plays_your_role():
    raw = game_data("Darius", ALLIES, ENEMIES)
    assert ingame.read_game(raw).opponent.champion == "monkeyking"
    for p in raw["allPlayers"]:
        p.update(position="", scores=None)
    g = ingame.read_game(raw)
    assert g.opponent is None and g.me.earned == 0


def behind(me, foe, mine=(), theirs=(), gold=900, **kw):
    """(the usual build, the one when that opponent is ahead)."""
    s = Situation(fighter(me, *mine), LANE[me], [fighter("Jarvan IV"), fighter("Thresh")],
                  [fighter(foe, *theirs), fighter("Sejuani"), fighter("Zed"), fighter("Leona")], gold, 600.0)
    data = ITEMS, read_probuilds(probuilds_page(me), ITEMS), read_overview(overview(me, ROLE_KEY[me]), LANE[me], "17")
    return suggest(s, *data, **kw), suggest(replace(s, behind=Behind(CHAMP[foe], [ITEM[i] for i in theirs], 1200, 1)), *data, **kw)


def test_catch_up_build():
    usual, now = behind("Darius", "Aatrox")
    assert names(usual)[0] == "Stridebreaker" and names(now)[0] == "Plated Steelcaps"
    assert now.rows[0].why == ["protects you from Aatrox"] and [i.name for i in now.usual] == names(usual)
    assert now.buy_now[0].name == "Cloth Armor"  # the part that helps at once
    _usual, now = behind("Darius", "Vladimir")
    assert names(now)[0] == "Mercury's Treads" and now.rows[0].why[0] == "protects you from Vladimir"
    usual, now = behind("Ahri", "Zed", ["Sorcerer's Shoes", "Malignance"])
    assert names(usual)[2] == "Shadowflame" and names(now)[2] == "Zhonya's Hourglass" and now.buy_now[0].name == "Cloth Armor"
    usual, now = behind("Jinx", "Kai'Sa")  # she needs her damage either way
    assert names(usual) == names(now) and [i.name for i in now.usual] == names(now) and usual.behind is None
    for b in (now, usual):
        assert len(set(names(b))) == len(b.rows) == 6


def test_catch_up_build_of_a_chosen_player():
    core = [ITEM[i] for i in ("Youmuu's Ghostblade", "Death's Dance", "Dead Man's Plate")]
    usual, now = behind("Darius", "Aatrox", core=core, like="RaiderGO")
    assert names(usual)[0] == "Youmuu's Ghostblade" and names(now)[:2] == ["Plated Steelcaps", "Dead Man's Plate"]
    assert "Youmuu's Ghostblade" in names(now) and now.rows[1].core_of == "RaiderGO"


def their_damage(*enemies, before=None):
    return read_teams(Situation(fighter("Darius"), Lane.TOP, [], [fighter(*e) for e in enemies], 500, 600.0,
                                shown=before and (before.physical, before.mixes)), ITEMS)


def test_their_damage_stays_put_while_they_shop():
    team = [["Aatrox"], ["Sejuani"], ["Zed"], ["Ahri"], ["Leona"]]
    start = their_damage(*team)
    for n, bought in {0: ["Phage", "Long Sword"], 1: ["Chain Vest"], 2: ["Serrated Dirk"], 3: ["Needlessly Large Rod", "Dark Seal"]}.items():
        now = their_damage(*(e + bought if k == n else e for k, e in enumerate(team)), before=start)  # first one back to base
        assert now.physical == start.physical and not now.going
    ahead = their_damage(team[0] + ["Black Cleaver", "Sterak's Gage"], *team[1:], before=start)
    assert ahead.physical == start.physical and not ahead.going


def test_their_damage_follows_who_goes_the_other_way():
    team = [["Aatrox"], ["Sejuani"], ["Zed"], ["Ahri"]]
    # Kai'Sa could do either: her first big part tells, and one champion is enough to move it
    start = their_damage(*team, ["Kai'Sa"])
    magic = their_damage(*team, ["Kai'Sa", "Needlessly Large Rod"], before=start)
    attack = their_damage(*team, ["Kai'Sa", "B. F. Sword"], before=start)
    assert magic.physical < start.physical < attack.physical
    assert magic.going == {"Kai'Sa": "AP"} and attack.going == {"Kai'Sa": "AD"}
    both = their_damage(*team, ["Kai'Sa", "Needlessly Large Rod", "B. F. Sword"], before=start)
    assert both.going == {"Kai'Sa": "hybrid"} and magic.physical < both.physical < attack.physical
    # a Varus is physical, until he isn't
    start = their_damage(*team, ["Varus"])
    usual = their_damage(*team, ["Varus", "B. F. Sword"], before=start)
    assert usual.physical == start.physical and not usual.going
    full = their_damage(*team, ["Varus", "Nashor's Tooth", "Rabadon's Deathcap"], before=start)
    assert start.physical - full.physical >= 0.1 and full.going == {"Varus": "AP"}
    # and an Ahri with attack damage (it happens)
    assert their_damage(["Ahri", "Trinity Force", "Black Cleaver"]).going == {"Ahri": "AD"}
    assert their_damage(["Darius"], ["Lee Sin"], ["Jinx"]).physical > 0.85 and their_damage(["Ahri"], ["Leona"]).physical < 0.2


def test_our_own_team_counts_by_what_it_buys():
    def lack(*kaisa):
        return read_teams(Situation(fighter("Darius"), Lane.TOP, [fighter("Lee Sin"), fighter("Zed"), fighter("Kai'Sa", *kaisa),
                                                                 fighter("Thresh")], [fighter("Ahri")], 500), ITEMS).we_lack
    assert lack() == "" and lack("B. F. Sword") == "magic" and lack("Needlessly Large Rod") == ""


def test_watcher_reports_changes_only(monkeypatch):
    monkeypatch.setattr(ingame, "EVERY_SECONDS", 0.02)
    server, got = FakeGame(), []
    w = ingame.GameWatcher(got.append, port=server.port, protocol="http")
    w.start()
    try:
        time.sleep(0.1)
        assert got == []  # still on the loading screen
        server.data = game_data("Darius", ALLIES, ENEMIES)
        wait(lambda: len(got) == 1)
        server.data = {**server.data, "gameData": {**server.data["gameData"], "gameTime": 60.4}}
        time.sleep(0.1)
        assert len(got) == 1  # only the clock moved
        server.data = {**server.data, "gameData": {**server.data["gameData"], "gameTime": 40}}  # it stood still for a while: paused
        wait(lambda: len(got) == 2)
        got.pop()
        server.data = game_data("Darius", [("Darius", "TOP", ["Phage"]), *ALLIES[1:]], ENEMIES)
        wait(lambda: len(got) == 2)
        assert got[1].me.items == [ITEM["Phage"]]
        w.stop()
        wait(lambda: got[-1] is None)
    finally:
        w.stop()
        server.server.shutdown()


def test_fixture_is_riots_format():
    assert json.dumps(ITEMS_RAW)[:9] == '{"data": ' and len(CHAMPIONS) > 170


def test_what_their_damage_consists_of():
    dealt = {CHAMP[name]["key"]: read_damage(lolalytics_page(*DEALT[slug])) for name, slug in
             (("Darius", "darius"), ("Kai'Sa", "kaisa"), ("Zed", "zed"), ("Leona", "leona"))}
    kinds = lambda name, *bought: (lambda mix, way: (mix.percent(), way))(  # noqa: E731
        *damage_mix(CHAMP[name], [ITEM[i] for i in bought], ITEMS, dealt))
    assert kinds("Darius") == ({"AD": 77, "TD": 23}, "")  # no AP at all: not shown
    assert kinds("Darius", "Black Cleaver") == kinds("Darius")
    assert kinds("Kai'Sa") == ({"AD": 58, "AP": 42}, "")  # so little true damage doesn't matter
    (mix, way), (other, other_way) = kinds("Kai'Sa", "Nashor's Tooth"), kinds("Kai'Sa", "B. F. Sword")
    assert (way, other_way) == ("AP", "AD") and mix["AP"] >= 75 and other["AD"] >= 75
    assert all(v % 5 == 0 for v in [*mix.values(), *other.values()])  # worked out: not more exact than it is
    assert kinds("Kai'Sa", "Dagger", "Long Sword") == kinds("Kai'Sa")  # too early to tell
    for text in ("<title>Just a moment...</title>", "Physical Damage: 12"):
        with pytest.raises(ValueError):
            read_damage(text)


def test_which_abilities_deal_what():
    def deals(name, kind):
        return "".join(a.key[0] for a in read_abilities(ABILITIES_RAW[name]) if kind in a.deals)
    kinds = lambda name: [deals(name, k) for k in ("AD", "AP", "TD")]  # noqa: E731
    assert kinds("Darius") == ["PQW", "", "R"] and kinds("Shaco") == ["PQ", "WER", ""]
    assert kinds("Camille") == ["QWE", "R", "Q"]  # one ability can deal two kinds
    assert kinds("Vayne") == ["QE", "", "W"]  # her R gives attack damage, it doesn't deal any
    assert kinds("Kassadin") == ["", "QWER", ""]  # his passive takes less magic damage
    assert kinds("Fiora") == ["QE", "W", "PR"] and kinds("Nunu")[2] == ""  # his Q's true damage is for monsters
    assert [a.name for a in read_abilities(ABILITIES_RAW["Darius"])][-1] == "Noxian Guillotine"


def enemy_team(*enemies, hide=(), **now):
    """Real averages and Riot's real texts. enemies: (name, bought, Fighter's other fields)."""
    dealt = {CHAMP[ABILITIES_RAW[i]["id"]]["key"] if i in CHAMP else next(c["key"] for c in CHAMPIONS if c["id"] == i):
             read_damage(lolalytics_page(*DEALT[i.lower()])) for i in ABILITIES_RAW if i.lower() in DEALT}
    abilities = {c["key"]: read_abilities(ABILITIES_RAW[c["id"]]) for c in CHAMPIONS if c["id"] in ABILITIES_RAW and c["name"] not in hide}
    team = [Fighter(CHAMP[name], [ITEM[i] for i in bought], **more) for name, bought, more in enemies]
    return read_teams(Situation(fighter("Jinx"), Lane.ADC, [], team, dealt=dealt, abilities=abilities, **now), ITEMS)


def test_only_damage_they_really_have_in_this_game():
    def aatrox(*bought, **more):
        t = enemy_team(("Aatrox", bought, more))
        return t.mixes["Aatrox"].percent(), [(x.what, getattr(x.of, "name", x.of)) for x in t.sources["Aatrox"]["TD"]]
    # 5% true damage on average, but none of his abilities deals any: only if he has something that does
    without = {"AD": 92, "AP": 8}
    assert aatrox() == aatrox(spells=("SummonerFlash", "SummonerTeleport")) == (without, [])
    assert aatrox(spells=("SummonerFlash", "SummonerDot")) == ({"AD": 87, "AP": 8, "TD": 5}, [("spell", "SummonerDot")])
    assert aatrox(spells=("SummonerFlash", "SummonerSmite")) == (without, [])  # doesn't work on champions until it's upgraded
    assert aatrox(spells=("SummonerFlash", "SummonerSmite+"))[1] == [("spell", "SummonerSmite+")]
    assert aatrox("Bastionbreaker")[1] == [("item", "Bastionbreaker")] and aatrox("Shadowflame", "Black Cleaver")[1] == []
    assert aatrox(keystone=RUNE["First Strike"])[1] == [("rune", RUNE["First Strike"])] and aatrox(keystone=RUNE["Conqueror"])[1] == []
    # Cheap Shot isn't shown in the game: possible, so it's said, but it doesn't count
    t = enemy_team(("Zed", [], {"trees": (8100, 8200)}), ("Aatrox", [], {"trees": (8000, 8400)}))
    assert t.mixes["Zed"].maybe and not t.mixes["Aatrox"].maybe and "TD" not in t.mixes["Zed"].percent()
    # what's in the ability texts needs nothing else
    assert enemy_team(("Darius", [], {})).mixes["Darius"].percent() == {"AD": 77, "TD": 23}
    assert enemy_team(("Darius", [], {}), hide=("Darius",)).mixes["Darius"].source == "guess"  # not checked yet


def test_all_together_is_the_sum_of_the_averages():
    t = enemy_team(("Darius", [], {}), ("Leona", [], {"spells": ("SummonerDot",)}))
    ad, ap, td = (sum(DEALT[n][k] for n in ("darius", "leona")) for k in range(3))
    assert t.total.source == "games" and t.total.percent() == {"AD": round(100 * ad / (ad + ap + td)), "AP": 20, "TD": 18}
    t = enemy_team(("Darius", [], {}), ("Kai'Sa", ["Nashor's Tooth"], {}))
    assert t.total.source == "items" and t.going == {"Kai'Sa": "AP"}  # no average for an AP Kai'Sa
    adaptive = enemy_team(("Kai'Sa", ["Nashor's Tooth"], {"keystone": RUNE["Electrocute"]})).sources["Kai'Sa"]
    assert [x.what for x in adaptive["AP"]] == ["ability", "ability", "rune", "item"]


def test_which_items_deal_damage_themselves():
    deals = {i.name: "".join(sorted(i.deals)) for i in ITEMS.by_id.values()}
    assert {n: deals[n] for n in ("Blade of The Ruined King", "Thornmail", "Bastionbreaker", "Black Cleaver", "Morellonomicon", "Shadowflame",
                                  "Tear of the Goddess", "Ardent Censer", "Heartsteel", "Force of Nature", "Long Sword")} == {
        "Blade of The Ruined King": "AD", "Thornmail": "AP", "Bastionbreaker": "TD", "Black Cleaver": "", "Morellonomicon": "", "Shadowflame": "",
        "Tear of the Goddess": "", "Ardent Censer": "AP", "Heartsteel": "AD", "Force of Nature": "", "Long Sword": ""}


def test_summoner_spells_whatever_the_language():
    data = game_data("Darius", [("Darius", "TOP", [])], [("Lee Sin", "JUNGLE", []), ("Zed", "MIDDLE", [])])
    game = ingame.read_game(data)
    assert game.me.spells == ("SummonerFlash", "SummonerTeleport") and game.me.trees == (8000, 8400)
    assert game.enemies[0].spells == ("SummonerFlash", "SummonerSmite") and game.enemies[1].spells[1] == "SummonerDot"
    spells = data["allPlayers"][1]["summonerSpells"]
    spells["summonerSpellTwo"]["rawDisplayName"] = "GeneratedTip_SummonerSpell_SummonerSmiteAvatarOffensive_DisplayName"
    spells["summonerSpellOne"] = {"displayName": "?"}
    assert ingame.read_game(data).enemies[0].spells == ("SummonerSmite+",)
    del data["allPlayers"][1]["summonerSpells"]
    assert ingame.read_game(data).enemies[0].spells == ()


def test_damage_is_loaded_once_and_kept(data):
    urls, wukong = [], {**CHAMP["Darius"], "id": "MonkeyKing", "name": "Wukong", "key": 62}
    get = lambda url: (urls.append(url), page(url))[1]  # noqa: E731
    b = BuildData(data, [*CHAMPIONS, wukong], page=get)
    for _ in range(3):
        for cid in (62, CHAMP["Zed"]["key"]):
            b.prefetch_damage(cid)
        wait(lambda: len(b.dealt) == 2)
    assert sorted(urls) == ["https://lolalytics.com/lol/wukong/build/", "https://lolalytics.com/lol/zed/build/"]
    zed = CHAMP["Zed"]["key"]
    wait(lambda: zed in b.abilities)
    assert b.dealt[62].percent() == {"AD": 79, "AP": 13, "TD": 8}
    b2 = BuildData(data, CHAMPIONS, page=lambda url: pytest.fail(url))
    b2._load_damage(CHAMP["Zed"]["key"])
    again = LiveData(data.names_by_id, "16.24.1", fetch=lambda url: pytest.fail(url), cache_dir=data.dir)
    b3 = BuildData(again, CHAMPIONS, page=lambda url: pytest.fail(url))
    b3._load_abilities(zed)
    assert b3.abilities[zed] == b.abilities[zed]
    again.close()
    assert b2.dealt == {CHAMP["Zed"]["key"]: b.dealt[CHAMP["Zed"]["key"]]}


def test_the_games_clock_goes_on(monkeypatch):
    now = [50.0]
    monkeypatch.setattr(ingame.time, "monotonic", lambda: now[0])
    game = ingame.read_game(game_data("Darius", [("Darius", "TOP", [])], [], seconds=600.5))
    now[0] += 12
    assert game.clock == 612.5 and game.seconds == 600.5


def test_watcher_says_when_the_game_stops_answering(monkeypatch):
    monkeypatch.setattr(ingame, "EVERY_SECONDS", 0.02)
    server, got = FakeGame(), []
    w = ingame.GameWatcher(got.append, port=server.port, protocol="http")
    w.start()
    try:
        time.sleep(0.15)
        assert got == []  # the loading screen isn't a lost connection
        server.data = data = game_data("Darius", ALLIES, ENEMIES)
        wait(lambda: len(got) == 1)
        server.data = None
        wait(lambda: len(got) == 2)
        assert got[1].lost and got[1].enemies == got[0].enemies
        time.sleep(0.1)
        assert len(got) == 2  # said once
        server.data = data
        wait(lambda: len(got) == 3)
        assert not got[2].lost and not got[2].over
        server.data = {**data, "events": {"Events": [{"EventID": 0, "EventName": "GameStart"}, {"EventID": 9, "EventName": "GameEnd"}]}}
        wait(lambda: len(got) == 4)
        assert got[3].over
    finally:
        w.stop()
        server.server.shutdown()


KAYLES = [("Kayle", Lane.TOP), ("Ekko", Lane.JG), ("Kayle", Lane.MID), ("Miss Fortune", Lane.ADC), ("Lulu", Lane.SUP)]


def test_a_champion_can_be_there_twice():
    team = [Fighter(CHAMP[n], lane=lane) for n, lane in KAYLES]
    t = read_teams(Situation(fighter("Darius"), Lane.TOP, [], team), ITEMS)
    assert list(t.mixes) == ["Kayle (Top)", "Ekko", "Kayle (Mid)", "Miss Fortune", "Lulu"]
    one = read_teams(Situation(fighter("Darius"), Lane.TOP, [], team[1:]), ITEMS)
    assert t.physical < one.physical and t.total.ap > one.total.ap  # both of them count
    assert labels([Fighter(CHAMP["Kayle"]), Fighter(CHAMP["Kayle"])]) == ["Kayle (1)", "Kayle (2)"] and champion_of("Kayle (Mid)") == "Kayle"


def test_mostly_one_kind_of_damage_decides_and_is_said():
    def against(*enemies):
        data = read_probuilds(probuilds_page("Darius"), ITEMS), read_overview(overview("Darius", ROLE_KEY["Darius"]), LANE["Darius"], "17")
        return suggest(Situation(fighter("Darius"), Lane.TOP, [fighter("Lee Sin")], [Fighter(CHAMP[n]) for n in enemies], 500, 600.0), ITEMS, *data)
    ap = against("Kayle", "Ekko", "Kayle", "Miss Fortune", "Lulu")
    assert ap.teams.mostly() == ("AP", 4)
    why = {r.item.name: r.why for r in ap.rows}
    assert "Mercury's Treads" in why and "Plated Steelcaps" not in why
    assert "good against magic damage" in why["Mercury's Treads"]
    assert not any("against physical" in w for r in ap.rows for w in r.why)
    ad = against("Zed", "Lee Sin", "Jinx", "Darius", "Lulu")
    assert ad.teams.mostly() == ("AD", 4) and "Plated Steelcaps" in [r.item.name for r in ad.rows]
    assert against("Zed", "Ahri", "Jinx", "Lulu", "Garen").teams.mostly() == ("", 0)  # a normal team: nothing to say


def test_numbers_of_games_on_the_real_page():
    """MID.GG's page of Jarvan IV: the first version took "34,268 ranked games" for a streamer's."""
    page_ = (Path(__file__).parent / "fixtures" / "mid_jarvan.html").read_text(encoding="utf-8")
    assert read_mid(page_, RUNES, ITEMS).players == [("agurin", "agurin", 188), ("clid", "Clid", 76), ("gryffinn", "Gryffinn", 23),
                                                      ("jankos", "Jankos", 21)]  # lol_nemesis has 7 games, but no page


def test_the_same_account_only_once(loaded):
    b, cid = loaded()
    b.typed = [["riot:EUW1:Some One#EUW", "Some One"], ["riot:EUW1:some one#euw", "some one"]]
    b._typed_games = lambda key, champion: 16
    assert [p.shown for p in b.players(cid) if p.key.startswith("riot:")] == ["Some One#EUW"]


# ------------------------------------------------------------------ who's listed for a champion, and loading them

SURGE_PAGE = ["Stormraider's Surge", "Nimbus Cloak", "Celerity", "Gathering Storm", "Triumph", "Legend: Alacrity"]


def test_real_answers_of_deeplol():
    from lol_matchup_checker import deeplol
    from fake_builds import DEEPLOL_RAW

    mains = deeplol.read_mains(DEEPLOL_RAW["mastery_rank"], "EUW1")
    assert [(m["name"], m["status"], m["games"]) for m in mains] == [
        ("XYZ", "Pro", 23), ("XYZ", "Pro", 64), ("BallistoLoL", "Streamer", 27), ("Fristi", "Pro", 8)]  # not the one who's neither
    assert mains[1]["account"] == ["EUW1", "XYZ", "NR002"] and mains[1]["puuid"] == "AtNr"
    adam = deeplol.read_played(DEEPLOL_RAW["match"], 122)
    assert adam.versus == 79 and adam.won and tidy(adam.runes, RUNES) and adam.runes[0] == SURGE
    assert [ITEMS.by_id[i].name for i in adam.items if i in ITEMS.by_id and ITEMS.by_id[i].finished] == [
        "Mercury's Treads", "Trinity Force", "Sterak's Gage", "Spear of Shojin"]  # as he bought them
    assert deeplol.read_played(DEEPLOL_RAW["no_such_match"], 122) is None and deeplol.read_played(DEEPLOL_RAW["match"], 1) is None
    assert [a.riot_id for a, _id in deeplol.read_accounts(DEEPLOL_RAW["strm_pro_info"])][:1] == ["zeus#ili"]  # played last
    assert len(deeplol.read_accounts(DEEPLOL_RAW["strm_pro_info"])) == 3 and deeplol.read_accounts(DEEPLOL_RAW["nobody"]) == []
    for junk in (None, [], {}, {"data_list": None}, {"data_list": [{}]}, {"account_list": [{}]}, {"participants_list": None}):
        assert deeplol.read_mains(junk, "KR") == [] and deeplol.read_accounts(junk) == [] and deeplol.read_played(junk, 122) is None


def test_which_match_it_was_is_read_from_probuilds():
    games = read_probuilds(page("https://probuilds.net/champions/details/Darius").decode(), ITEMS, RUNES)
    assert [g.match for g in games[:3]] == ["KR_122000", "KR_122001", "KR_122002"] and len({g.match for g in games}) == len(games)
    # the start of a game on the real page
    real = ('<a href="/match?m=EUW1_8092134999&amp;p=604&amp;c=122" class="match-link"><div><span class="time-ago">11h ago</span><span> 31:02 </span></div>'
            '<div><img src="null"><span>EUW</span></div><div><span class="player-name">CeoChaos</span></div><img alt="122 League of Legends Champion">'
            '<span>vs</span><img alt="875 League of Legends Champion"><img src="https://x/item/3142.webp" alt=""></a>')
    first, = read_probuilds(real, ITEMS, RUNES)
    assert (first.match, first.player, first.versus, first.items) == ("EUW1_8092134999", "CeoChaos", 875, [3142])


def test_only_who_really_plays_it(deeplol):
    site, start = deeplol
    site.main["EUW1", "Darius"] = [("xyz#nr001", "XYZ", "pro", 23), ("XYZ#NR002", "XYZ", "pro", 64), ("Aitch#Are", "", "", 83)]
    site.main["KR", "Darius"] = [("ri us#KR1", "Rius", "Streamer", 55)]
    b = start()
    b.people.add(("Canyon", "Pro", "GEN"), Account("KR", "JUGKING", "kr"), CHAMP["Darius"]["key"])  # seen on Darius once
    cid = loaded_like(b, ("", ""))
    wait(lambda: cid in b.mid and cid in b.mains)
    shown = {p.name: p for p in b.players(cid)}
    assert (shown["XYZ"].games, shown["XYZ"].status, shown["XYZ"].key) == (87, "Pro", "dl:XYZ")  # both of his accounts
    assert shown["Rius"].games == 55 and {"EUWXYZ", "RaiderGO", "Adam"} <= shown.keys()
    assert not {"Canyon", "Broxah", "Sponge", ""} & shown.keys() and not [n for n in shown if n.startswith("Player ")]  # once on ProBuilds
    assert "Canyon" in {p.name for p in b.not_seen_on(cid)}  # can still be looked up
    site.down = True  # started again the next day, without a connection
    again = start(now=30 * 3600)
    loaded_like(again, ("", ""))
    wait(lambda: cid in again.mains)
    assert "XYZ" in {p.name for p in again.players(cid)}


def test_everyone_who_is_listed_can_be_loaded(deeplol):
    """That's what the list is for: a rune page and items for whoever you choose."""
    site, start = deeplol
    surge, bruiser = [RUNE[x] for x in SURGE_PAGE], ["Doran's Shield", "Boots", "Stridebreaker", "Plated Steelcaps", "Sterak's Gage"]
    site.main["EUW1", "Darius"] = [("XYZ#NR002", "XYZ", "pro", 64)]
    site.add("EUW1", "XYZ#NR002", ("XYZ", "Pro", "-"), [("Darius", surge, bruiser)] * 18)
    theirs = [g for g in read_probuilds(page("https://probuilds.net/champions/details/Darius").decode(), ITEMS, RUNES) if g.player == "Adam"]
    site.pro_matches = {g.match: (" Nothing much#EUW", "Darius", surge, bruiser) for g in theirs}
    b = start()
    cid = loaded_like(b, ("", ""))
    wait(lambda: cid in b.mid and cid in b.mains)
    listed = b.players(cid)
    assert {"XYZ", "Adam", "RaiderGO", "EUWXYZ"} <= {p.name for p in listed}
    for p in listed:
        if p.name == "EUWXYZ":
            continue  # (the stand-in has no page about him)
        like = (p.key, p.name)
        loaded_like(b, like)
        assert b.setups[cid, p.key] and b.found_games(cid, p.key) and (cid, p.key) not in b.nothing, p.name
        assert b.advice(cid, Lane.TOP, like).note.startswith(p.name + ":") and b.suggest(game(), like).like == p.name
    adam = b.own_games[cid, "pro:Adam"]
    assert len(adam) == min(15, len(theirs)) and adam[0].runes == surge  # full pages, not only the keystone ProBuilds shows
    assert "adam" not in b.people.known or not b.people.known["adam"].accounts  # DeepLoL has no idea whose account that is
    site.requests.clear()
    later = start(now=60)
    loaded_like(later, ("pro:Adam", "Adam"))
    assert len(later.own_games[cid, "pro:Adam"]) == len(adam) and not of_players(site)  # every match is downloaded only once


def test_a_pro_whose_matches_cant_be_found(deeplol):
    """DeepLoL doesn't have them: then it's what ProBuilds shows, their items and their keystone."""
    _site, start = deeplol
    b = start()
    cid = loaded_like(b, ("pro:Adam", "Adam"))
    b1 = b.suggest(game(CONQUEROR), ("pro:Adam", "Adam"))
    assert not b.setups[cid, "pro:Adam"] and b1.like == "Adam" and names(b1)[0] == "Trinity Force" and not b.failed
    assert "Adam" in {p.name for p in b.players(cid)}


def test_names_are_written_differently(deeplol):
    """ProBuilds says FEBIVEN, DeepLoL Febiven: it's the same player, and his games are his."""
    _site, start = deeplol
    b = start()
    b.people.add(("ADAM", "Pro", "ZYB"), Account("EUW1", "x", "y"))
    cid = loaded_like(b, ("", ""))
    adam = next(p for p in b.players(cid) if p.name == "ADAM")
    loaded_like(b, (adam.key, adam.name))
    b1 = b.suggest(game(CONQUEROR), (adam.key, adam.name))
    assert adam.key == "pro:Adam" and b1.like == "ADAM" and names(b1)[0] == "Trinity Force"


def test_accounts_are_found_by_the_name(deeplol):
    """Nobody has seen Canyon's account before: DeepLoL knows it by his name."""
    site, start = deeplol
    b = start()
    b.people.add(("Canyon", "Pro", "GEN"), Account("KR", "renamed long ago", "kr"))
    cid = loaded_like(b, ("dl:Canyon", "Canyon"))
    assert len(b.own_games[cid, "dl:Canyon"]) == 6 and any("strm_pro_info" in u for u in site.requests)


def test_hardly_any_games_is_said(deeplol):
    site, start = deeplol
    tag, games = site.accounts["KR", "JUGKING#kr"]
    elise = ("Elise", *games[0][1:])
    site.accounts["KR", "JUGKING#kr"] = (tag, [games[0]] * 2 + [elise] * 10)
    b = start()
    like = ("dl:Canyon", "Canyon")
    b.people.has_games("Canyon", CHAMP["Darius"]["key"], 9)
    cid = loaded_like(b, like)
    assert b.found_games(cid, like[0]) is False and (cid, like[0]) in b.nothing
    assert b.hardly_plays(cid, *like) == "Canyon has only 2 games on Darius in the latest 12 matches"
    b1, everyone = b.suggest(game(CONQUEROR), like), b.suggest(game(CONQUEROR))
    assert b1.like == "" and names(b1) == names(everyone)
    again = start(now=60)  # and that's remembered
    assert again.people.known["canyon"].champions[str(cid)] == 2
