"""u.gg data-file mode, tested against a real (trimmed) u.gg matchups file for Darius, patch 26.23.

The expected numbers come from a real page-scraping run on 26 Nov; the file is from 28 Nov, so
u.gg had ~40% more games by then and win rates may differ by up to ~1 point.
"""

import asyncio
import json
from pathlib import Path

import pytest

from lol_matchup_checker import cli, counters
from lol_matchup_checker.data import Lane
from lol_matchup_checker.ugg_data import (DataUnavailable, MatchupFile, NotFound, UggData, best_lane,
                                          lane_opponents, matchup_sheet)

FIXTURES = Path(__file__).parent / "fixtures"
RAW = json.loads((FIXTURES / "ugg_matchups_darius.json").read_text(encoding="utf-8"))
NAMES = {122: "Darius", 121: "Kha'Zix", 59: "Jarvan IV", 60: "Elise", 517: "Sylas", 64: "Lee Sin", 234: "Viego",
         104: "Graves", 141: "Kayn", 62: "Wukong", 120: "Hecarim", 876: "Lillia", 86: "Garen", 266: "Aatrox",
         24: "Jax", 58: "Renekton", 777: "Yone", 875: "Sett", 11: "Master Yi", 254: "Vi"}


def darius() -> MatchupFile:
    return MatchupFile("Darius", RAW, NAMES)


@pytest.mark.parametrize("opponent, darius_wr_from_pages", [
    ("Jarvan IV", 51.05), ("Elise", 50.48), ("Kha'Zix", 53.10), ("Sylas", 52.21)])
def test_win_rates_match_what_u_gg_pages_showed(opponent, darius_wr_from_pages):
    m = darius().win_rate_vs(Lane.JG, opponent)
    assert m.champ_playing == "Darius" and m.champ_against == opponent
    assert abs(m.win_rate - darius_wr_from_pages) < 1.0


def test_both_directions_add_up_to_100():
    f = darius()
    mine, theirs = f.win_rate_vs(Lane.JG, "Kha'Zix"), f.opponent_win_rate(Lane.JG, "Kha'Zix")
    assert (theirs.champ_playing, theirs.champ_against) == ("Kha'Zix", "Darius")
    assert mine.matches == theirs.matches == 585
    assert round(mine.win_rate + theirs.win_rate, 2) == 100.0


def test_reads_world_emerald_plus_not_another_region():
    raw = {"1": {"17": {"1": [[[121, 0, 99999]], "x"]}}, **{k: v for k, v in RAW.items() if k != "1"}}
    assert MatchupFile("Darius", raw, NAMES).rows[Lane.JG]["Kha'Zix"] == (275, 585)


def test_role_detection_and_opponents():
    f = darius()
    lane, games = best_lane(f)
    assert lane == Lane.TOP and max(games, key=games.get) == Lane.TOP
    assert 0 < games[Lane.JG] < games[Lane.TOP]  # only counts the opponents this test knows by name
    top_opps = [o.name for o in f.opponents(Lane.TOP)][:3]
    assert top_opps[0] == "Garen"
    jungle = lane_opponents([f], Lane.JG, 0.5)
    assert jungle[0].name == "Lee Sin" and all(o.pick_rate >= 0.5 for o in jungle)


def test_matchup_sheet_marks_missing_pairs():
    f = darius()
    matchups, failures = matchup_sheet([f], Lane.JG, ["Lee Sin", "Darius", "Not A Real Opponent"])
    assert [m.champ_against for m in matchups] == ["Lee Sin"]
    assert failures == [("Darius", "Not A Real Opponent", "no games on u.gg")]


def test_bad_format_raises_data_unavailable():
    with pytest.raises(DataUnavailable):
        MatchupFile("Darius", {"12": {}}, NAMES)
    with pytest.raises(DataUnavailable):
        MatchupFile("Darius", {"12": {"17": {"1": [[["x", "y"]], "t"]}}}, NAMES)


def fake_fetch(available_patches=("16_23",), fail=False):
    calls = []

    def fetch(url):
        calls.append(url)
        if fail:
            raise ConnectionError("offline")
        if url.endswith("versions.json"):
            return ["16.24.1", "16.23.1"]
        if url.endswith("champion.json"):
            return {"data": {n: {"key": str(k), "name": n} for k, n in NAMES.items()}}
        if "/matchups/" in url:
            if not any(f"/matchups/{p}/" in url for p in available_patches):
                raise NotFound(url)
            return RAW
        raise AssertionError(url)

    fetch.calls = calls
    return fetch


def test_newest_patch_without_data_falls_back_to_previous():
    fetch = fake_fetch(available_patches=("16_23",))
    data = UggData(fetch=fetch, log=lambda m: None)
    asyncio.run(data.load())
    asyncio.run(data.matchups("Darius"))
    assert data.patch == "16_23" and data.patch_label == "26.23"
    assert [u.split("/matchups/")[1].split("/")[0] for u in fetch.calls if "/matchups/" in u] == ["16_24", "16_23"]


def test_offline_raises_data_unavailable():
    data = UggData(fetch=fake_fetch(fail=True))
    with pytest.raises(DataUnavailable):
        asyncio.run(data.load())


def test_gen_uses_data_files(tmp_path, monkeypatch, capsys):
    import lol_matchup_checker.ugg_data as ugg

    monkeypatch.setattr(ugg, "_get_json", fake_fetch())
    monkeypatch.setattr(ugg.UggData.__init__, "__defaults__", (None, print, None, ugg._get_json))
    collect = {}
    args = cli.build_parser().parse_args(["gen", "--lane", "jg", "--champs", "darius", "--out", str(tmp_path / "m.xlsx")])
    assert asyncio.run(cli.cmd_gen(args, collect)) == 0
    out = capsys.readouterr().out
    assert "u.gg is showing data for patch 26.23." in out and "browser" not in out
    got = {(m.champ_playing, m.champ_against): m for m in collect["matchups"]}
    assert got[("Darius", "Kha'Zix")].matches == 585
    assert collect["patch"] == "26.23" and (tmp_path / "m.xlsx").exists()


def test_counters_use_data_files(tmp_path, monkeypatch, capsys):
    import lol_matchup_checker.ugg_data as ugg

    monkeypatch.setattr(ugg.UggData.__init__, "__defaults__", (None, print, None, fake_fetch()))
    collect = {}
    args = counters.build_parser().parse_args(["darius", "--lane", "jg", "--out", str(tmp_path / "c.xlsx")])
    assert asyncio.run(counters.run(args, collect)) == 0
    result = collect["results"][0]
    kz = next(m for m in result.matchups if m.champ_playing == "Kha'Zix")
    assert (kz.champ_against, kz.matches, kz.win_rate) == ("Darius", 585, 47.01)
    assert "Best counters vs Darius (jungle, patch 26.23)" in capsys.readouterr().out


def test_counters_auto_lane_from_data(monkeypatch, capsys):
    import lol_matchup_checker.ugg_data as ugg

    monkeypatch.setattr(ugg.UggData.__init__, "__defaults__", (None, print, None, fake_fetch()))
    args = counters.build_parser().parse_args(["darius", "--no-excel"])
    assert asyncio.run(counters.run(args)) == 0
    assert "Darius is played top in" in capsys.readouterr().out


def test_falls_back_to_scraping_when_data_unavailable(tmp_path, monkeypatch, capsys):
    import lol_matchup_checker.ugg_data as ugg
    from lol_matchup_checker import scraper
    from test_counters import FakeScraper

    monkeypatch.setattr(ugg.UggData.__init__, "__defaults__", (None, print, None, fake_fetch(fail=True)))
    monkeypatch.setattr(scraper, "UggScraper", FakeScraper)
    args = counters.build_parser().parse_args(["robal", "--no-excel"])
    assert asyncio.run(counters.run(args)) == 0
    out = capsys.readouterr().out
    assert "Falling back to loading u.gg's pages in a browser" in out
