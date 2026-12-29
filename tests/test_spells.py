"""Which summoner spells to take: read from LoLalytics, put together for the enemy team, shown next to the runes."""

import pytest

from fake_builds import CHAMP, CHAMPIONS, ITEMS_RAW, NotFound, page, spells_page, taken
from fake_league_client import session
from lol_matchup_checker import spells
from lol_matchup_checker.builds import BuildData
from lol_matchup_checker.data import Lane
from lol_matchup_checker.live import LiveData, parse_session

FLASH, SMITE, HEAL, IGNITE, EXHAUST = (f"Summoner{x}" for x in ("Flash", "Smite", "Heal", "Dot", "Exhaust"))
BARRIER, CLEANSE, GHOST = (f"Summoner{x}" for x in ("Barrier", "Boost", "Haste"))


def table(name, lane=Lane.ADC):
    return spells.as_table(taken(name), lane)


def advise(champion, *enemies, lane=Lane.ADC, **kw):
    return spells.advise(champion, table(champion.lower(), lane), {e: table(f"{champion.lower()}/{e.lower()}", lane) for e in enemies}, **kw)


def pairs(advice):
    return [c.spells for c in advice.choices]


def test_reading_the_page():
    assert spells.read_spells(spells_page(taken("jinx/leona"))) == taken("jinx/leona")
    assert spells.read_spells(spells_page([])) == []
    for broken in ("<p>nothing</p>", '<script type="qwik/json">{"objs": [1, {"a": "0"}]}</script>', '<script type="qwik/json">{"objs": [}</script>'):
        with pytest.raises(ValueError):
            spells.read_spells(broken)


def test_smite_is_for_the_jungle():
    assert not any(SMITE in p for p in table("jinx"))
    assert list(table("wukong", Lane.JG))[0] == (FLASH, SMITE) and all(SMITE in p for p in table("wukong", Lane.JG))
    assert not table("wukong", Lane.TOP)


def test_the_enemy_team_decides():
    assert pairs(advise("Jinx")) == [(FLASH, BARRIER)]
    one = advise("Jinx", "Leona")
    assert pairs(one) == [(FLASH, BARRIER), (FLASH, CLEANSE)]
    assert one.choices[1].why == "5% of Jinx players take them, 32% against Leona"
    all_ = advise("Jinx", "Leona", "Amumu", "Ahri", "Caitlyn")
    assert pairs(all_)[0] == (FLASH, CLEANSE) and all_.choices[0].why.endswith("32% against Leona and 10% against Amumu")
    assert pairs(advise("Jinx", "Zed", "Caitlyn")) == [(FLASH, BARRIER)]


def test_a_few_games_dont_count_much():
    """Flash and Exhaust win 57% on Darius against Aatrox: in 166 games."""
    advice = advise("Darius", "Aatrox", lane=Lane.TOP)
    assert pairs(advice) == [(FLASH, GHOST), (FLASH, IGNITE)]
    lucky = {(FLASH, HEAL): (100.0, 30), (FLASH, BARRIER): (0.0, 5)}
    assert pairs(spells.advise("Jinx", table("jinx"), {"Leona": lucky})) == [(FLASH, BARRIER)]


def test_not_the_same_as_your_partner():
    def with_(*theirs):
        return advise("Lux", lane=Lane.SUP, partner=("Jinx", theirs))
    assert pairs(with_(FLASH, BARRIER))[0] == (FLASH, HEAL)
    twice = with_(FLASH, HEAL)
    assert pairs(twice)[0] == (FLASH, IGNITE) and next(c for c in twice.choices if HEAL in c.spells).warning == "Jinx has Heal already"
    assert next(c for c in with_(FLASH, EXHAUST).choices if EXHAUST in c.spells).warning == "Jinx has Exhaust already"


def test_nothing_known():
    assert spells.advise("Jinx", {}, {}) is None
    assert spells.usual_pair("Jinx", [4, 21], 212_465, 269_915, Lane.ADC).choices[0].why == "79% of Jinx players take them"
    assert spells.usual_pair("Jinx", [], 0, 0, Lane.ADC) is None and spells.usual_pair("Jinx", [4, 11], 5, 9, Lane.ADC) is None


# ---- loading

def data_from(tmp_path, page):
    def fetch(url):
        if url.endswith("/item.json"):
            return ITEMS_RAW
        raise OSError("down")
    data = LiveData({c["key"]: c["name"] for c in CHAMPIONS}, "16.24.1", fetch=fetch, cache_dir=tmp_path)
    return data, BuildData(data, CHAMPIONS, page=page)


def wait(data):
    for job in list(data._jobs.values()):
        job.exception(5)


JINX, LEONA, DARIUS, VAYNE = (CHAMP[n]["key"] for n in ("Jinx", "Leona", "Darius", "Vayne"))


def test_loading_and_keeping(tmp_path):
    asked = []

    def counted(url):
        asked.append(url)
        return page(url)
    data, builds = data_from(tmp_path, counted)
    assert builds.spell_advice(JINX, Lane.ADC, {}) == "loading"
    builds.prefetch_spells(JINX, Lane.ADC, {LEONA: None})
    wait(data)
    assert sorted(asked) == ["https://lolalytics.com/lol/jinx/build/?lane=bottom", "https://lolalytics.com/lol/jinx/vs/leona/build/?lane=bottom"]
    assert pairs(builds.spell_advice(JINX, Lane.ADC, {LEONA: None}))[1] == (FLASH, CLEANSE)
    builds.prefetch_spells(JINX, Lane.ADC, {LEONA: None})
    data2, again = data_from(tmp_path, counted)
    again.prefetch_spells(JINX, Lane.ADC, {LEONA: None})
    wait(data2)
    assert len(asked) == 2 and len(again.spell_tables) == 2  # read from the disk
    data.close(), data2.close()


def test_the_opponents_lane_counts(tmp_path):
    data, builds = data_from(tmp_path, page)
    for place in (None, Lane.TOP):
        builds.prefetch_spells(DARIUS, Lane.TOP, {VAYNE: place})
    wait(data)
    texts = [str(builds.spell_advice(DARIUS, Lane.TOP, {VAYNE: place})) for place in (None, Lane.TOP)]
    assert "18% against Vayne" not in texts[0] and "18% against Vayne" in texts[1]
    data.close()


def test_without_lolalytics(tmp_path):
    def down(url):
        raise NotFound(url) if "/vs/" in url else OSError("down")
    data, builds = data_from(tmp_path, down)
    builds.prefetch_spells(JINX, Lane.ADC, {LEONA: None})
    wait(data)
    assert builds.spell_advice(JINX, Lane.ADC, {LEONA: None}) == "failed"
    row = [[1, 1, 8000, 8300, [8010]], [212465, 108183, [4, 21]], [1, 1, [1055]], [1, 1, [3006]], None, [], [137106, 269915]]
    builds.overview[JINX] = {"12": {"17": {"3": [row]}}}
    advice = builds.spell_advice(JINX, Lane.ADC, {LEONA: None})
    assert pairs(advice) == [(FLASH, BARRIER)] and advice.source == "from u.gg"
    data.close()


# ---- on the screen

pytest.importorskip("tkinter")
from test_sheet import app, root, settle, visible  # noqa: E402, F401 (fixtures)


@pytest.fixture
def bot_lane(app):  # noqa: F811
    s, pool = app.live, dict(app.live.pools)
    s.forget_game()
    s.pools["bottom"] = ["Jinx"]
    s.phase, s.rune_asked, s.spell_asked = "ChampSelect", True, True

    def pick(*enemies, mine=(4, 14)):
        raw = session("bottom", [("jungle", 64, True), ("bottom", JINX, True), ("middle", 103, True), ("top", DARIUS, True), ("utility", 117, True)],
                      [CHAMP[e]["key"] for e in enemies] + [0] * (5 - len(enemies)))
        raw["myTeam"][1].update(spell1Id=mine[0], spell2Id=mine[1])
        s.draft = s.last_draft = parse_session(raw)
        app.live_screen.redraw()
    yield pick
    s.pools.clear()
    s.pools.update(pool)
    s.spell_tips.set(True)
    s.draft = s.last_draft = None


def test_next_to_the_runes(app, bot_lane):  # noqa: F811
    s = app.live
    bot_lane("Leona")
    settle(app, lambda: "32% against Leona" in visible(app))
    assert "Flash + Barrier" in visible(app) and "Runes to take" in visible(app) and "you have them" not in visible(app)
    bot_lane("Leona", "Amumu", "Ahri", "Caitlyn", mine=(1, 4))
    settle(app, lambda: "10% against Amumu" in visible(app))
    assert "✓ you have them" in visible(app)
    assert s.spells_now(s.draft, JINX).choices[0].spells == (FLASH, CLEANSE)


def test_asked_once_and_switched_off(app, bot_lane):  # noqa: F811
    s, screen = app.live, app.live_screen
    s.rune_asked = s.spell_asked = False
    bot_lane("Leona")
    settle(app, lambda: "Summoner spells" in visible(app))
    assert "This is a rune suggestion." in visible(app) and "spell suggestion" not in visible(app)  # one at a time
    s.rune_asked = True
    settle(app, lambda: "This is a spell suggestion." in visible(app))
    screen.keep_spells(False)
    assert "Summoner spells" not in visible(app) and s.spell_asked and "Runes to take" in visible(app)
    s.spell_tips.set(True)
    s.option_changed(s.spell_tips)
    screen.redraw()
    assert "Summoner spells" in visible(app) and "This is a spell suggestion." not in visible(app)
