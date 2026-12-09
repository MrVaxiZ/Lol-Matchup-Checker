"""Live champ select: League client connection, reading the draft, guessing lanes, fast answers."""

import json
import time

import pytest

from lol_matchup_checker import lcu
from lol_matchup_checker.data import Lane
from lol_matchup_checker.live import LiveData, guess_lanes, lobby_lane, parse_session, reliable_wr

from fake_league_client import ALLIES_START, FakeLeagueClient, session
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
