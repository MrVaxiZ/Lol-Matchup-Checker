"""Which summoner spells to take: read from LoLalytics, put together for the enemy team, shown next to the runes."""

import pytest

from fake_builds import CHAMP, CHAMPIONS, ITEMS_RAW, NotFound, game_data, page, skilled, spells_page, taken
from fake_league_client import session
from lol_matchup_checker import spells
from lol_matchup_checker.builds import BuildData
from lol_matchup_checker.data import Lane
from lol_matchup_checker.ingame import read_game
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
    order, paths = skilled("darius")
    assert spells.read_played(spells_page(taken("darius"), order, paths)) == {"spells": taken("darius"), "skills": order, "paths": paths}
    assert spells.read_played(spells_page([])) == {"spells": [], "skills": [], "paths": []}
    for broken in ("<p>nothing</p>", '<script type="qwik/json">{"objs": [1, {"a": "0"}]}</script>', '<script type="qwik/json">{"objs": [}</script>'):
        with pytest.raises(ValueError):
            spells.read_played(broken)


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


# ---- skills

def played(name, lane=Lane.TOP):
    order, paths = skilled(name)
    return spells.as_played({"spells": [], "skills": order, "paths": paths}, lane)


def test_what_to_max_first():
    first, *others = spells.advise_skills("Darius", played("darius"), {"Aatrox": played("darius/aatrox")}).choices
    assert (first.order, first.start, first.why) == ("QEW", "WQE", "91% of Darius players do that") and not others
    both = spells.advise_skills("Karma", played("karma"), {}).choices
    assert [c.order for c in both] == ["QEW", "EQW"] and both[0].start == "QEW"
    assert both[1].start == "QEW"


def test_udyr_maxes_r():
    choices = spells.advise_skills("Udyr", played("udyr"), {}).choices
    assert [(c.order, c.start) for c in choices] == [("QEW", "QRW"), ("RWQ", "QRW"), ("REQ", "")]


def test_skills_from_ugg():
    advice = spells.usual_skills("Darius", "QEW", list("QWEQQRQEQE"))
    assert (advice.choices[0].order, advice.choices[0].start) == ("QEW", "QWE") and "u.gg" in advice.choices[0].why
    assert spells.usual_skills("Darius", "", []) is None and spells.advise_skills("Darius", spells.Played(), {}) is None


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
    builds.prefetch_played(JINX, Lane.ADC, {LEONA: None})
    wait(data)
    assert sorted(asked) == ["https://lolalytics.com/lol/jinx/build/?lane=bottom", "https://lolalytics.com/lol/jinx/vs/leona/build/?lane=bottom"]
    assert pairs(builds.spell_advice(JINX, Lane.ADC, {LEONA: None}))[1] == (FLASH, CLEANSE)
    builds.prefetch_played(JINX, Lane.ADC, {LEONA: None})
    data2, again = data_from(tmp_path, counted)
    again.prefetch_played(JINX, Lane.ADC, {LEONA: None})
    wait(data2)
    assert len(asked) == 2 and len(again.played) == 2  # read from the disk
    data.close(), data2.close()


def test_the_opponents_lane_counts(tmp_path):
    data, builds = data_from(tmp_path, page)
    for place in (None, Lane.TOP):
        builds.prefetch_played(DARIUS, Lane.TOP, {VAYNE: place})
    wait(data)
    texts = [str(builds.spell_advice(DARIUS, Lane.TOP, {VAYNE: place})) for place in (None, Lane.TOP)]
    assert "18% against Vayne" not in texts[0] and "18% against Vayne" in texts[1]
    data.close()


def test_without_lolalytics(tmp_path):
    def down(url):
        raise NotFound(url) if "/vs/" in url else OSError("down")
    data, builds = data_from(tmp_path, down)
    builds.prefetch_played(JINX, Lane.ADC, {LEONA: None})
    wait(data)
    assert builds.spell_advice(JINX, Lane.ADC, {LEONA: None}) == "failed"
    row = [[1, 1, 8000, 8300, [8010]], [212465, 108183, [4, 21]], [1, 1, [1055]], [1, 1, [3006]], [9, 5, list("QWEQQ"), "QWE"], [], [137106, 269915]]
    builds.overview[JINX] = {"12": {"17": {"3": [row]}}}
    advice = builds.spell_advice(JINX, Lane.ADC, {LEONA: None})
    assert pairs(advice) == [(FLASH, BARRIER)] and advice.source == "from u.gg"
    assert builds.skill_advice(JINX, Lane.ADC, {LEONA: None}).choices[0].order == "QWE"
    data.close()


# ---- on the screen

pytest.importorskip("tkinter")
from test_sheet import app, root, settle, visible  # noqa: E402, F401 (fixtures)


@pytest.fixture
def bot_lane(app):  # noqa: F811
    s, pool = app.live, dict(app.live.pools)
    s.forget_game()
    s.pools["bottom"] = ["Jinx"]
    s.phase, s.rune_asked, s.spell_asked, s.skill_asked = "ChampSelect", True, True, True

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
    s.skill_tips.set(True)
    s.skill_asked = True
    s.draft = s.last_draft = None


def test_next_to_the_runes(app, bot_lane):  # noqa: F811
    s = app.live
    bot_lane("Leona")
    settle(app, lambda: "32% against Leona" in visible(app))
    assert "Flash + Barrier" in visible(app) and "Runes to take" in visible(app) and "you have them" not in visible(app)
    bot_lane("Leona", "Amumu", "Ahri", "Caitlyn", mine=(1, 4))
    settle(app, lambda: "10% against Amumu" in visible(app))
    assert "✓ you have them" in visible(app)
    assert s.runes_now().spells.choices[0].spells == (FLASH, CLEANSE)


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


def test_skills_next_to_the_runes(app, bot_lane):  # noqa: F811
    s, screen = app.live, app.live_screen
    s.spell_asked = s.skill_asked = False
    bot_lane("Leona")
    settle(app, lambda: "Q  ›  W  ›  E" in visible(app))
    assert "start with Q, W, E" in visible(app) and "98% of Jinx players do that" in visible(app)
    assert "This is a spell suggestion." in visible(app) and "skill suggestion" not in visible(app)  # one at a time
    s.spell_asked = True
    settle(app, lambda: "This is a skill suggestion." in visible(app))
    screen.keep_skills(False)
    assert "Skills to max" not in visible(app) and s.skill_asked and "Summoner spells" in visible(app)


def test_skills_during_the_game(app):  # noqa: F811
    s = app.live
    s.forget_game()
    s.phase, s.game = "InProgress", None

    def play(level):
        s.game_seen(read_game(game_data("Darius", [("Darius", "TOP", [], (level, 50, 0, 0)), ("Lulu", "UTILITY", [])],
                                        [("Aatrox", "TOP", []), ("Leona", "UTILITY", [])], 500, 300)))
        app.live_screen.redraw()
    play(3)
    settle(app, lambda: "start with W, Q, E" in visible(app))
    assert "Max" in visible(app)
    card = app.live_screen.left
    for asked in (True, False):  # also below the question
        s.build_asked = asked
        app.live_screen.redraw()
        app.root.update()
        lines = card.widget.pack_slaves()
        lowest = max(lines, key=lambda w: w.winfo_y() + w.winfo_height())
        assert any(w.winfo_class() == "Label" and w.cget("text") == "Max" for line in lowest.winfo_children() for w in line.winfo_children())
        assert card.widget.winfo_height() - lowest.winfo_y() - lowest.winfo_height() < 20
    s.build_asked = True
    s.skill_tips.set(False)
    assert "start with" not in visible(app)
    s.skill_tips.set(True)
    play(16)
    assert "start with" not in visible(app)  # nothing left to choose
    s.forget_game()


@pytest.mark.parametrize("size", ["960x680", "1040x700", "1180x800"])
def test_numbers_are_never_cut_at_the_front(app, bot_lane, monkeypatch, size):  # noqa: F811
    """"57% of ..." once looked like "7% of ..." in a card that was too narrow for the text."""
    s, root = app.live, app.root
    long = "57% of Jinx players do that, 48% against Leona and 71% against Caitlyn"
    monkeypatch.setattr(s.builds, "skill_advice", lambda *_a: spells.SkillAdvice([spells.Skills("QWE", "QWE", long), spells.Skills("QEW", "QEW", long)]))
    before = root.geometry()
    root.geometry(size)
    root.deiconify()
    bot_lane("Leona", "Amumu", "Ahri", "Caitlyn", mine=(4, 21))
    settle(app, lambda: "57% of Jinx" in visible(app) and "10% against Amumu" in visible(app))
    for _ in range(5):
        root.update()

    def labels(widget):
        for child in widget.winfo_children():
            yield from labels(child)
            if child.winfo_class() == "Label" and child.winfo_ismapped() and child.cget("text"):
                yield child
    seen = [w for card in (app.live_screen.left, app.live_screen.right) for w in labels(card.widget)]
    assert any("57%" in w.cget("text") for w in seen)
    assert not [w.cget("text") for w in seen if w.winfo_reqwidth() > w.winfo_width() and str(w.cget("anchor")) != "w"]
    edge = app.live_screen.right.widget
    assert not [w.cget("text") for w in labels(edge) if "%" in w.cget("text")
                and w.winfo_rootx() + w.winfo_reqwidth() > edge.winfo_rootx() + edge.winfo_width()]
    root.geometry(before)
