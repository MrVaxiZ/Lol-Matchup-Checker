"""Live champ select: League client connection, reading the draft, guessing lanes, fast answers."""

import json
import time

import pytest

from lol_matchup_checker import lcu, player
from lol_matchup_checker.data import Lane
from lol_matchup_checker.live import LiveData, guess_lanes, lobby_lane, parse_session, reliable_wr
from lol_matchup_checker.ugg_data import RANK_LABELS

from fake_league_client import ALLIES_START, FakeLeagueClient, game, session
from fake_ugg import NAMES, ROLES, make_fetch

ID = {n: i for i, n in NAMES.items()}
LANES = list(Lane)


def shares(cid):
    return dict(zip(LANES, ROLES.get(NAMES[cid], (0, 1, 0, 0, 0))))


# ---------------------------------------------------------------- reading the client

def test_lockfile():
    c = lcu.parse_lockfile("LeagueClient:4321:61234:abc-DEF_1:https\n")
    assert (c.port, c.password, c.protocol) == (61234, "abc-DEF_1", "https")
    assert c.auth_header == "Basic cmlvdDphYmMtREVGXzE="
    assert lcu.parse_lockfile("garbage") is None


def test_session_and_lobby():
    allies = [("top", 86, True), ("jungle", 59, False), ("middle", 103, False), ("bottom", 0, False), ("utility", 412, True)]
    d = parse_session(session(allies=allies, enemies=(0, 122, 145, 0, 0), bans=(157, 238)))
    assert d.my_lane == Lane.JG
    assert d.me.intent == 59 and not d.me.locked
    assert d.enemy_ids == [122, 145]
    assert d.banned == {157, 238}
    assert d.taken == {86, 412, 122, 145}  # hovers don't count, locks do
    assert lobby_lane({"localMember": {"firstPositionPreference": "UTILITY"}}) == Lane.SUP
    assert lobby_lane({"localMember": {"firstPositionPreference": "FILL"}}) is None
    assert lobby_lane(None) is None


def test_lane_guess_uses_the_other_enemies():
    alone = guess_lanes([ID["Darius"]], shares)[ID["Darius"]]
    assert max(alone, key=alone.get) == Lane.TOP
    with_aatrox = guess_lanes([ID["Aatrox"], ID["Darius"], ID["Kai'Sa"], ID["Lulu"]], shares)[ID["Darius"]]
    assert max(with_aatrox, key=with_aatrox.get) == Lane.JG  # top is taken by Aatrox
    assert with_aatrox[Lane.JG] > 0.6


# ---------------------------------------------------------------- data

@pytest.fixture
def data(tmp_path):
    calls = []
    d = LiveData(NAMES, "16.24.1", fetch=make_fetch(calls=calls), cache_dir=tmp_path)
    d.calls = calls
    yield d
    d.close()


def test_thin_new_patch_uses_previous(data):
    assert data.patch_ready().result() == "16_23"
    assert "26.24 is new" in data.patch_note


def test_answer_is_instant_once_pool_is_loaded(data):
    pool = ["Jarvan IV", "Elise", "Kha'Zix", "Sylas"]
    data.prefetch(pool + ["Darius"])
    for n in pool + ["Darius"]:
        data.file(n).result()
    data.tier_list().result()
    draft = parse_session(session(allies=[("top", 86, True), ("jungle", 0, False)], enemies=(122,), bans=(121,)))
    t0 = time.perf_counter()
    ans = data.answer(Lane.JG, pool, "Darius", draft=draft)
    elapsed = (time.perf_counter() - t0) * 1000
    assert elapsed < 20, elapsed
    assert [r.champion for r in ans.picks][-1] == "Kha'Zix" and ans.picks[-1].unavailable == "banned"
    ok = [r for r in ans.picks if not r.unavailable]
    assert [r.reliable for r in ok] == sorted((r.reliable for r in ok), reverse=True)
    assert all(r.usual is not None for r in ans.picks)
    assert ans.counters and all(r.games >= 100 for r in ans.counters)
    assert [r.reliable for r in ans.counters] == sorted((r.reliable for r in ans.counters), reverse=True)


def test_disk_cache_works_offline(data, tmp_path):
    data.file("Darius").result()
    data.tier_list().result()
    offline = LiveData(NAMES, "16.24.1", fetch=lambda url: (_ for _ in ()).throw(OSError("offline")), cache_dir=tmp_path)
    try:
        assert offline.file("Darius").result().win_rate_vs(Lane.JG, "Lee Sin") is not None
        assert offline.tier_list().result()[Lane.TOP][ID["Darius"]][1] > 0
    finally:
        offline.close()


def test_reliable_ordering():
    assert reliable_wr(52.5, 2000) > reliable_wr(53.0, 100)


def test_lane_opponent_waits_until_someone_fits(data):
    data.tier_list().result()
    d = parse_session(session(allies=ALLIES_START, enemies=(0, 0, 145, 117, 0)))
    who, chance, _ = data.lane_opponent(d, Lane.JG)
    assert who is None  # an ADC and a support: neither is the jungler
    d = parse_session(session(allies=ALLIES_START, enemies=(266, 122, 145, 117, 0)))
    who, chance, _ = data.lane_opponent(d, Lane.JG)
    assert who == "Darius" and chance > 0.6


# ---------------------------------------------------------------- the whole thing against a fake client

@pytest.mark.parametrize("websocket", [True, False])
def test_watcher_follows_champ_select(tmp_path, websocket):
    client = FakeLeagueClient(websocket=websocket).start()
    lockfile = client.write_lockfile(tmp_path)
    got = []
    watcher = lcu.Watcher(lambda kind, data, at: got.append((kind, data)), finder=lcu.Finder(str(lockfile)))
    watcher.start()
    try:
        deadline = time.time() + 5
        while not any(k == "status" and d.startswith("connected") for k, d in got) and time.time() < deadline:
            time.sleep(0.02)
        if websocket:
            while not client.subscribed("session") and time.time() < deadline:
                time.sleep(0.02)
        client.set("phase", "ChampSelect")
        client.set("session", session(allies=ALLIES_START, enemies=(0, 122)))
        while not any(k == "session" and d and parse_session(d).enemy_ids == [122] for k, d in got) and time.time() < deadline:
            time.sleep(0.01)
        assert any(k == "session" and d and parse_session(d).enemy_ids == [122] for k, d in got)
        assert ("status", "connected" if websocket else "connected-polling") in got
    finally:
        watcher.stop()
        client.stop()


def test_websocket_frames_both_sizes(tmp_path):
    client = FakeLeagueClient().start()
    creds = lcu.parse_lockfile(client.write_lockfile(tmp_path).read_text())
    ws = lcu.WebSocket(creds)
    try:
        ws.send(json.dumps([5, "OnJsonApiEvent_lol-champ-select_v1_session"]))
        while not client.subscribed("session"):
            time.sleep(0.01)
        big = session(allies=ALLIES_START, enemies=(1, 2, 3, 4, 5))
        big["padding"] = "x" * 70000  # > 64 KB: the 8-byte length form
        client.set("session", big)
        msg = json.loads(ws.recv())
        assert msg[0] == 8 and len(msg[2]["data"]["padding"]) == 70000
    finally:
        ws.close()
        client.stop()


def test_stale_lockfile_counts_as_not_running(tmp_path):
    (tmp_path / "lockfile").write_text("LeagueClient:1:1:pw:http")  # nothing listens on port 1
    got = []
    w = lcu.Watcher(lambda kind, data, at: got.append((kind, data)), finder=lcu.Finder(str(tmp_path / "lockfile")))
    w.start()
    try:
        deadline = time.time() + 3
        while ("status", "waiting") not in got and time.time() < deadline:
            time.sleep(0.02)
        assert ("status", "waiting") in got
    finally:
        w.stop()


def test_ban_suggestions(data):
    pool = ["Jarvan IV", "Elise", "Sylas"]
    for n in pool:
        data.file(n).result()
    data.tier_list().result()
    draft = parse_session(session(allies=[("top", 86, True), ("jungle", 59, False), ("middle", 113, False)],
                                  bans=(203,), my_ban=0))
    assert draft.my_ban == "pending"
    bans = data.ban_suggestions(Lane.JG, pool, draft)
    assert bans and len(bans) <= 3
    names = [b.champion for b in bans]
    assert not set(names) & {"Jarvan IV", "Elise", "Sylas", "Kindred", "Sejuani"}  # pool, banned, teammate's hover
    assert all(b.threat > 0 and b.pick_rate >= 1 for b in bans)
    assert [b.score for b in bans] == sorted((b.score for b in bans), reverse=True)
    worst_champ, worst_wr = bans[0].worst
    assert worst_champ in pool and worst_wr < 50
    assert parse_session(session(allies=ALLIES_START, my_ban=157)).my_ban == "done"
    assert parse_session(session(allies=ALLIES_START)).my_ban == ""


# ---------------------------------------------------------------- before your opponent is known

def ready(data, pool):
    for n in pool:
        data.file(n).result()
    data.tier_list().result()


def test_safest_pick(data):
    pool = ["Jarvan IV", "Elise", "Sylas"]
    ready(data, pool)
    draft = parse_session(session(allies=[("top", 86, True), ("jungle", 0, False)], enemies=(145, 0), bans=(517,)))
    ans = data.answer(Lane.JG, pool, None, draft=draft)
    assert [r.unavailable for r in ans.safest] == ["", "", "banned"]  # what you can't pick is last
    assert ans.safest[0].win_rate >= ans.safest[1].win_rate
    assert 40 < ans.safest[0].win_rate < 60
    # worked out by hand for one champion
    row = next(r for r in ans.safest if r.champion == "Elise")
    f, lane = data.files["Elise"], data.ranking[Lane.JG]
    parts = [(lane[ID[o]][1], reliable_wr(100 * (g - w) / g, g)) for o, (w, g) in f.rows[Lane.JG].items()
             if ID[o] in lane and o not in ("Sylas", "Garen", "Kai'Sa")]
    assert row.win_rate == pytest.approx(sum(w * wr for w, wr in parts) / sum(w for w, _ in parts), abs=0.01)
    name, wr = row.worst
    assert wr < row.win_rate and name != "Sylas"
    # the exact answer replaces it once the opponent is known; nothing outside champ select
    assert not data.answer(Lane.JG, pool, "Darius", draft=draft).safest
    assert not data.answer(Lane.JG, pool, None).safest


def test_safest_pick_changes_with_the_bans(data):
    ready(data, ["Elise"])
    before = data.safest_picks(Lane.JG, ["Elise"])[0]
    banned = parse_session(session(allies=ALLIES_START, bans=(ID[before.worst[0]],)))
    after = data.safest_picks(Lane.JG, ["Elise"], banned)[0]
    assert after.worst[0] != before.worst[0] and after.win_rate > before.win_rate


def test_old_patches_are_deleted(data):
    for name in ("m_16_20_17_122.json", "ranking_16_20_17.json"):
        (data.dir / name).write_text("{}")
    ready(data, ["Elise"])
    names = {p.name for p in data.dir.iterdir()}
    assert not any("16_20" in n for n in names) and any(n.startswith("m_16_23") for n in names)


# ---------------------------------------------------------------- your rank and results

def test_rank_from_client():
    solo = {"queueMap": {"RANKED_SOLO_5x5": {"tier": "GOLD"}, "RANKED_FLEX_SR": {"tier": "IRON"}}}
    assert RANK_LABELS[player.rank_from_stats(solo)] == "Gold"
    solo["queueMap"]["RANKED_SOLO_5x5"]["tier"] = "NONE"
    assert RANK_LABELS[player.rank_from_stats(solo)] == "Iron"
    assert player.rank_from_stats({"queues": [{"queueType": "RANKED_SOLO_5x5", "tier": "MASTER"}]}) == "14"
    for odd in (None, [], {}, {"queueMap": None}, {"queueMap": {"RANKED_SOLO_5x5": None}}):
        assert player.rank_from_stats(odd) is None
    assert set(player.TIER_TO_RANK.values()) <= set(RANK_LABELS)


def test_your_results():
    games = [game(1, 60, True), game(2, 60, False), game(3, 60, True, queue=400), game(4, 60, True, queue=450),  # ARAM
             game(5, 60, False, seconds=200),  # remake
             game(6, 64, False), {"gameId": 7}, {"queueId": 420, "gameDuration": 1800, "participants": [{}]}]
    assert player.record_by_champion(games) == {60: (2, 1), 64: (0, 1)}
    assert player.games_from_history({"games": {"games": games}}) == games
    assert player.games_from_history({"message": "nope"}) == player.games_from_history(None) == []


def test_watcher_reads_rank_and_results_again_after_a_game(tmp_path, monkeypatch):
    client = FakeLeagueClient().start()
    client.tier = "SILVER"
    client.history = [game(i, 60, i % 3 > 0) for i in range(45)]
    got = []
    watcher = lcu.Watcher(lambda kind, data, at: got.append((kind, data)), finder=lcu.Finder(str(client.write_lockfile(tmp_path))))
    real = watcher._load_player
    monkeypatch.setattr(watcher, "_load_player", lambda wait_s=0: real(0))
    watcher.start()

    def wait_for(n):
        deadline = time.time() + 5
        while len(found := [d for k, d in got if k == "player"]) < n and time.time() < deadline:
            time.sleep(0.01)
        return found[n - 1]
    try:
        assert wait_for(1) == ("6", {60: (30, 15)})  # all three pages
        while not client.subscribed("phase"):
            time.sleep(0.01)
        client.history.insert(0, game(99, 64, True))
        client.set("phase", "InProgress")
        client.set("phase", "EndOfGame")
        assert wait_for(2)[1] == {60: (30, 15), 64: (1, 0)}
    finally:
        watcher.stop()
        client.stop()


# ---------------------------------------------------------------- team hints

def champ(name, tags, attack, magic):
    return {"name": name, "tags": tags.split(), "attack": attack, "magic": magic}


GAREN, ZED, JINX = champ("Garen", "Fighter Tank", 7, 1), champ("Zed", "Assassin", 9, 1), champ("Jinx", "Marksman", 9, 4)
AHRI, LULU = champ("Ahri", "Mage Assassin", 3, 8), champ("Lulu", "Support Mage", 4, 7)
ELISE, SEJUANI = champ("Elise", "Assassin Fighter", 6, 7), champ("Sejuani", "Tank", 5, 6)


def test_team_gaps():
    pool = [ELISE, SEJUANI]
    no_magic = "hardly any magic damage"
    assert player.team_gaps([ZED, JINX], pool) == []  # too early to tell
    assert player.team_gaps([GAREN, ZED, JINX], pool) == [(no_magic, ["Elise", "Sejuani"])]
    assert player.team_gaps([AHRI, ZED, LULU], pool) == [("no tank", ["Sejuani"])]
    assert player.team_gaps([GAREN, AHRI, JINX, LULU], pool) == []
    assert player.team_gaps([ZED, JINX, LULU], []) == [(no_magic, []), ("no tank", [])]
    assert player.team_gaps([champ("Amumu", "Tank Mage", 2, 8), ZED, JINX], pool) == []
    assert player.team_gaps([champ("Newone", "Fighter Tank", 0, 0), ZED, JINX], pool) == []  # not rated yet
    assert [player.damage(champ(n, t, a, m)) for n, t, a, m in (
        ("Teemo", "Marksman Assassin", 5, 7), ("Ezreal", "Marksman Mage", 7, 6), ("Gwen", "Fighter", 7, 5))] == [
        "magic", "physical", "magic"]


def test_refresh_asks_for_everything_again(tmp_path):
    client, got = FakeLeagueClient().start(), []
    client.set("phase", "Lobby")
    watcher = lcu.Watcher(lambda kind, data, at: got.append((kind, data)), finder=lcu.Finder(str(client.write_lockfile(tmp_path))))
    watcher.refresh()  # not connected yet: nothing to ask
    watcher.start()
    try:
        end = time.time() + 5
        while not client.subscribed("session") and time.time() < end:
            time.sleep(0.01)
        time.sleep(0.2)
        got.clear()
        watcher.refresh()
        wanted = [("phase", "Lobby"), ("lobby", None), ("session", None)]
        while not all(x in got for x in wanted) and time.time() < end:
            time.sleep(0.01)
        assert all(x in got for x in wanted)
    finally:
        watcher.stop()
        client.stop()
