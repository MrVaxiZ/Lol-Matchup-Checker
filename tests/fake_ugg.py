"""Offline stand-in for u.gg + Riot downloads, built from one real u.gg file (tests and demos)."""

from __future__ import annotations

import copy
import json
import random
from pathlib import Path

from lol_matchup_checker.ugg_data import BASE, DDRAGON, NotFound

FIXTURE = Path(__file__).parent / "fixtures" / "ugg_matchups_darius.json"
NAMES = {122: "Darius", 86: "Garen", 64: "Lee Sin", 103: "Ahri", 222: "Jinx", 412: "Thresh", 145: "Kai'Sa",
         117: "Lulu", 266: "Aatrox", 59: "Jarvan IV", 60: "Elise", 121: "Kha'Zix", 517: "Sylas", 157: "Yasuo",
         238: "Zed", 203: "Kindred", 77: "Udyr", 245: "Ekko", 876: "Lillia", 14: "Sion", 31: "Cho'Gath",
         35: "Shaco", 56: "Nocturne", 36: "Dr. Mundo", 902: "Milio", 113: "Sejuani", 154: "Zac", 104: "Graves",
         234: "Viego", 11: "Master Yi", 141: "Kayn", 421: "Rek'Sai", 107: "Rengar", 120: "Hecarim", 254: "Vi"}
# share of each champion's games per lane (top, jungle, mid, adc, support)
ROLES = {"Darius": (.86, .11, .03, 0, 0), "Garen": (.9, 0, .1, 0, 0), "Aatrox": (.96, 0, .04, 0, 0),
         "Ahri": (0, 0, 1, 0, 0), "Jinx": (0, 0, 0, 1, 0), "Kai'Sa": (0, 0, .02, .98, 0), "Thresh": (0, 0, 0, 0, 1),
         "Lulu": (.02, 0, .08, 0, .9), "Sylas": (.05, .3, .65, 0, 0), "Yasuo": (.2, 0, .6, .2, 0), "Zed": (0, 0, 1, 0, 0),
         "Sion": (.8, .05, 0, 0, .15), "Cho'Gath": (.7, .1, .2, 0, 0), "Dr. Mundo": (.6, .4, 0, 0, 0)}
LANE_KEYS = ("top", "jungle", "mid", "adc", "supp")


def versions(latest="16.24.1"):
    return [latest, "16.23.1"]


def make_fetch(names=NAMES, newest_share=0.12, calls: list | None = None, latest="16.24.1"):
    """fetch(url) like ugg_data._get_json. The newest patch (16_24) has only `newest_share` of the
    games of 16_23, like the day after a patch. Every champion gets Darius's real rows, nudged a bit."""
    base_raw = json.loads(FIXTURE.read_text())
    for ranks in base_raw.values():  # the file has Emerald+; make up some other ranks
        for rank, share in (("5", 0.6), ("12", 0.05)):
            ranks[rank] = {role: [[[r[0], round(r[1] * share), round(r[2] * share)] for r in entry[0]], *entry[1:]]
                           for role, entry in ranks["17"].items()}

    def matchups(cid: int, factor: float):
        raw = copy.deepcopy(base_raw)
        rnd = random.Random(cid)
        for region in raw.values():
            for rank in region.values():
                for role, entry in rank.items():
                    rows = [r for r in entry[0] if r[0] != cid]
                    if cid != 122 and not any(r[0] == 122 for r in rows):
                        g = rnd.randint(300, 2400)
                        rows.append([122, round(g * rnd.uniform(0.44, 0.56)), g])
                    for r in rows:
                        wr = min(0.95, max(0.05, r[1] / max(1, r[2]) + rnd.uniform(-0.04, 0.04)))
                        r[2] = max(1, round(r[2] * factor))
                        r[1] = round(r[2] * wr)
                    entry[0] = rows
        return raw

    def ranking():
        out = {}
        for i, key in enumerate(LANE_KEYS):
            rows = []
            for cid, name in names.items():
                share = ROLES.get(name, (0, 1, 0, 0, 0))[i]  # everyone else: a jungler
                g = round(40000 * share)
                if g:
                    rows.append([str(cid), [], round(g * (0.47 + (cid % 7) * 0.01)), g])
            out[key] = rows
        return [out]

    def fetch(url: str):
        if calls is not None:
            calls.append(url)
        if url == f"{DDRAGON}/api/versions.json":
            return versions(latest)
        if url.startswith(f"{DDRAGON}/cdn/") and url.endswith("champion.json"):
            return {"data": {n: {"key": str(c), "name": n, "id": n.replace(" ", "")} for c, n in names.items()}}
        if url.startswith(f"{BASE}/champion_ranking/"):
            return ranking()
        if url.startswith(f"{BASE}/matchups/"):
            patch, cid = url.split("/")[-4], int(url.split("/")[-2])
            if patch == "16_23":
                return matchups(cid, 1.0)
            if patch == "16_24" and latest.startswith("16.24"):
                return matchups(cid, newest_share)
            raise NotFound(url)
        raise NotFound(url)

    return fetch
