"""Offline stand-ins for ProBuilds.net, u.gg's build files and Riot's in-game data (tests and demos).

The page has what a real ProBuilds page has, in the same order (time, server, player, both champions,
score, keystone, items with their stats), but the players and games are made up."""

from __future__ import annotations

import json
import random
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from lol_matchup_checker.ugg_data import NotFound

FIXTURES = Path(__file__).parent / "fixtures"
ITEMS_RAW = json.loads((FIXTURES / "items.json").read_text(encoding="utf-8"))
ABILITIES_RAW = json.loads((FIXTURES / "abilities.json").read_text(encoding="utf-8"))  # Riot's texts of a few champions
RUNES_RAW = json.loads((FIXTURES / "runes.json").read_text(encoding="utf-8"))
RUNE = {r["name"]: r["id"] for t in RUNES_RAW for slot in t["slots"] for r in slot["runes"]}
CHAMPIONS_RAW = json.loads((FIXTURES / "champions.json").read_text(encoding="utf-8"))
CHAMPIONS = [{"id": c["id"], "name": c["name"], "key": int(c["key"]), "tags": c["tags"], "attack": c["info"]["attack"],
              "magic": c["info"]["magic"]} for c in CHAMPIONS_RAW["data"].values()]
CHAMP = {c["name"]: c for c in CHAMPIONS}
ITEM = {v["name"]: int(k) for k, v in ITEMS_RAW["data"].items()}

# champion -> (opponents, [(item, share of games)])
PRO = {
    "Darius": (["Aatrox", "Vladimir", "Yorick", "Ornn"], [
        ("Stridebreaker", .62), ("Sterak's Gage", .55), ("Dead Man's Plate", .4), ("Force of Nature", .24),
        ("Plated Steelcaps", .35), ("Mercury's Treads", .3), ("Swiftmarch", .2), ("Spear of Shojin", .2),
        ("Trinity Force", .2), ("Spirit Visage", .15), ("Randuin's Omen", .12), ("Thornmail", .1), ("Jak'Sho, The Protean", .15),
        ("Youmuu's Ghostblade", .12), ("Chempunk Chainsword", .08), ("Black Cleaver", .15), ("Phage", .2)]),
    "Jinx": (["Kai'Sa", "Caitlyn", "Ezreal"], [
        ("Yun Tal Wildarrows", .8), ("Infinity Edge", .85), ("Berserker's Greaves", .5), ("Gunmetal Greaves", .4),
        ("Runaan's Hurricane", .5), ("Lord Dominik's Regards", .35), ("Mortal Reminder", .25), ("Bloodthirster", .2),
        ("Guardian Angel", .1), ("Phantom Dancer", .3), ("Mercurial Scimitar", .08), ("Immortal Shieldbow", .1)]),
    "Ahri": (["Zed", "Syndra", "Orianna"], [
        ("Luden's Echo", .5), ("Malignance", .4), ("Shadowflame", .6), ("Zhonya's Hourglass", .55), ("Sorcerer's Shoes", .6),
        ("Spellslinger's Shoes", .3), ("Rabadon's Deathcap", .4), ("Banshee's Veil", .3), ("Void Staff", .3), ("Cryptbloom", .15),
        ("Morellonomicon", .1), ("Mercury's Treads", .08), ("Lich Bane", .3)]),
}
CORE = {"Darius": (["Doran's Shield", "Health Potion"], ["Stridebreaker", "Plated Steelcaps", "Sterak's Gage", "Dead Man's Plate"]),
        "Jinx": (["Doran's Blade", "Health Potion"], ["Yun Tal Wildarrows", "Berserker's Greaves", "Infinity Edge", "Runaan's Hurricane"]),
        "Ahri": (["Doran's Ring", "Health Potion"], ["Malignance", "Sorcerer's Shoes", "Shadowflame", "Zhonya's Hourglass"])}


# Darius is played in two quite different ways: (keystone, share of games, player or None, items)
STYLES = {"Darius": [
    ("Stormraider's Surge", .6, None, [
        ("Youmuu's Ghostblade", .9), ("Dead Man's Plate", .8), ("Death's Dance", .5), ("Swiftmarch", .6), ("Mercury's Treads", .3),
        ("Force of Nature", .35), ("Spirit Visage", .25), ("Randuin's Omen", .25), ("Sterak's Gage", .3), ("Jak'Sho, The Protean", .2)]),
    ("Conqueror", .25, None, PRO["Darius"][1]),
    ("Conqueror", .15, "Adam", [("Trinity Force", 1), ("Sterak's Gage", .9), ("Plated Steelcaps", .8), ("Thornmail", .5)])]}


def probuilds_page(name: str, games: int = 45, styles: bool = False) -> str:
    foes, shares = PRO[name]
    rnd = random.Random(name)
    rows = []
    keystone, player = "Conqueror", None
    for n in range(games):
        if styles:
            keystone, _share, player, shares = rnd.choices(STYLES[name], [x[1] for x in STYLES[name]])[0]
        items = [i for i, p in shares if rnd.random() < p][:7]
        if "Luden's Echo" in items and "Malignance" in items:  # pros buy one or the other
            items.remove(rnd.choice(["Luden's Echo", "Malignance"]))
        ago = f"{n + 1}h ago" if n < 20 else f"{n // 10}d ago"
        cells = "".join(
            f'<li><img src="https://ddragon.example/cdn/16.24.1/img/item/{ITEM[i]}.png" alt="{ITEM[i]}"><div class="tip"><b>'
            f'{i.replace("&", "&amp;")}</b><p>{ITEMS_RAW["data"][str(ITEM[i])]["description"]}</p></div></li>' for i in items)
        foe = CHAMP[rnd.choice(foes)]["key"]
        rows.append(
            f'<a href="/match?m=KR_{CHAMP[name]["key"]}{n:03}&amp;p=604&amp;c={CHAMP[name]["key"]}" class="match-link"><div>{ago}</div><div>{rnd.randint(18, 40)}:12</div><div>KR</div><div>{player or f"Player {n}"}</div>'
            f'<img alt="{CHAMP[name]["key"]} League of Legends Champion"><span>vs</span>'
            f'<img alt="{foe} League of Legends Champion"><div>5 / 2 / 9</div><div>{keystone}</div><p>Gain stacks.</p><ul>{cells}</ul></a>')
    return ("<html><head><title>ProBuilds</title><script>var x = '1h ago';</script></head><body><h2>Common Items</h2>"
            '<img alt="item"><img alt="item">' + "".join(rows) + "</body></html>")


def overview(name: str, role: str = "4", games: int = 20000) -> dict:
    """u.gg's build file for one champion."""
    start, core = CORE[name]
    shares = PRO[name][1]
    late = [[[ITEM[i], round(games * p * .1 * .51), round(games * p * .1)] for i, p in shares if i not in core] for _slot in range(3)]
    entry = [[8200, 4100, 8000, 8200, [8010, 9111, 9104, 8299, 8275, 8234]], [games, games // 2, [4, 12]],
             [games, games // 2, [ITEM[i] for i in start]], [round(games * .2), round(games * .1), [ITEM[i] for i in core]],
             [games, games // 2, list("QWE"), "QWE"], late, [games // 2, games], False, [games, games // 2, ["5008", "5008", "5001"]]]
    return {"12": {rank: {role: [entry, "2026-12-26"]} for rank in ("17", "5", "8")}}


ROLE_KEY = {"Darius": "4", "Jinx": "3", "Ahri": "5"}


# physical, magic and true damage per game on LoLalytics, patch 16.24
DEALT = {"darius": (17385, 62, 5053), "shaco": (7914, 10655, 3604), "wukong": (15072, 2579, 1454), "kaisa": (14775, 10725, 422),
         "aatrox": (21511, 1955, 1138), "sejuani": (10381, 6691, 977), "zed": (25448, 1046, 2513), "leona": (2777, 6544, 709)}


def lolalytics_page(ad: int, ap: int, td: int) -> str:
    rows = zip(("Physical", "Magic", "True", "Total"), (ad, ap, td, ad + ap + td))
    return ("<h2>Stats</h2>" + "".join(f'<div class="x"><div q:key="1">{k} Damage:</div><div><!--t=1a-->{n:,}<!----></div><div>59 / 173</div></div>'
                                       for k, n in rows) + "<div>Damage Taken:</div><div>43,019</div>")


# how often pairs of summoner spells are taken: "spells/win rate/share/games", as LoLalytics had them in patch 16.24
TAKEN = {
    "jinx": "4_21/52.96/79.33/309750 3_4/52.39/7.49/29236 4_6/51.83/7.07/27622 1_4/52.22/5.3/20683 4_7/51.34/0.67/2604 4_14/46.71/0.09/334 4_11/50/0/9",
    "jinx/leona": "4_21/52.85/58.27/5167 1_4/52.32/32.28/2863 4_6/51/4.51/400 3_4/48.81/4.25/377 4_7/54.9/0.58/51 4_14/16.67/0.07/6",
    "jinx/amumu": "4_21/53.1/79.9/2179 1_4/49.08/9.94/271 4_6/57.36/4.73/129 3_4/60.83/4.4/120 4_7/40.91/0.81/22",
    "jinx/zed": "4_21/54.24/80.8/7552 3_4/54.02/9.19/859 4_6/52.5/5.56/520 1_4/51.42/3.77/352 4_7/41.51/0.57/53",
    "jinx/ahri": "4_21/51.85/78.52/10511 4_6/53.31/7.12/953 3_4/53.39/7.05/944 1_4/51.9/6.48/867 4_7/53.13/0.72/96",
    "jinx/caitlyn": "4_21/54.62/84.8/15338 4_6/53.79/5.62/1017 1_4/57.05/4.94/894 3_4/51.67/3.64/658 4_7/58.22/0.81/146",
    "darius": "4_6/51.67/65.15/173468 4_14/52.06/26.61/70853 3_4/51.48/6.94/18466 4_12/44.97/0.58/1532 6_14/50.39/0.39/1030 3_6/48.64/0.12/331",
    "darius/aatrox": "4_6/51.08/59.95/3690 4_14/52.01/36.3/2234 3_4/57.23/2.7/166 6_14/40.74/0.44/27 4_12/54.55/0.36/22 3_6/62.5/0.13/8",
    "darius/vayne": "4_6/52.68/62.88/2925 4_14/53.6/28.03/1304 3_4/50.85/7.61/354 4_12/51.52/0.71/33",
    "darius/vayne top": "4_6/49.96/59.88/1327 4_14/47.58/20.49/454 3_4/51.23/18.32/406 4_12/38.46/0.59/13",
    "lux": "4_7/53.19/44.15/2668 4_14/49.83/33.84/2045 3_4/53.43/20.04/1211 4_21/51.02/1.62/98",
    "wukong": "4_11/52.76/99.73/193847 6_11/55.03/0.17/338 11_14/56.52/0.08/161 3_11/44.44/0.01/27",
}


# the order of the skills: which one is maxed first ("order/win rate/share/games"), and the first ten points
SKILLED = {
    "jinx": ("QWE/53.7/98.2/370655 QEW/51.1/1.4/5299 WQE/52/0.4/1610", "1231141212/53/80/300000 1321141212/54/12/45000 1231141313/50/1/4000"),
    "darius": ("QEW/52.3/91/240239 QWE/48.3/8.2/21786 WQE/41.7/0.6/1573",
               "2131141313/52.2/34.2/90352 1231141313/52.8/19.8/52227 1321141313/52.2/16.3/43136 2311141313/52.4/14.8/39016 2131141212/48/1.8/4752"),
    "darius/aatrox": ("QEW/52.5/90.5/5500 QWE/46.5/8.8/535", "2131141313/51.4/27.4/1667 1321141313/54/21/1273 1231141313/53.4/20/1216 2311141313/52.5/17.2/1048"),
    "karma": ("QEW/51/57.1/156272 EQW/51.5/31.4/86143 QWE/48/6.6/17955 EWQ/50.6/4.5/12398",
              "1321141313/50.5/37.3/90000 1323343311/49.7/11.6/35084 1231141313/50.7/9.2/27946"),
    "udyr": ("QEW/54.1/58.2/39025 RWQ/51.8/15.9/10645 REQ/53.5/9.8/6588", "1423111313/53.9/48.4/33149 1423444242/52.4/17.7/12162 4123111313/54.2/6.3/4336"),
}


def skilled(name: str) -> tuple[list[list], list[list]]:
    """[[order, win rate, games]], [[path, win rate, games]]"""
    return tuple([[what, float(won), int(games)] for what, won, _share, games in (x.split("/") for x in part.split())]
                 for part in SKILLED.get(name, ("", "")))


def taken(name: str) -> list[list]:
    """[[spell, spell, win rate, games]]"""
    return [[*map(int, pair.split("_")), float(won), int(games)] for pair, won, _share, games in (x.split("/") for x in TAKEN[name].split())]


def spells_page(rows: list[list], skills: list[list] = (), paths: list[list] = ()) -> str:
    """The part of a LoLalytics page that has them: one list of everything, that refers to itself in base 36."""
    objs: list = ["something", {"spell": "0", "other": "0"}, {"spells": "3!"}, {"1": "0"}] + ["x"] * 40

    def put(x) -> str:
        n, out = len(objs), ""
        objs.append(x)
        while n or not out:
            n, out = n // 36, "0123456789abcdefghijklmnopqrstuvwxyz"[n % 36] + out
        return out
    def table(rows) -> str:
        return put([put([put(what), put(won), put(1.0), put(games)]) for what, won, games in rows])
    objs.append({"skillEarly": "0", "spells": table([(f"{a}_{b}", won, games) for a, b, won, games in rows]),
                 "skillOrder": table(skills), "skill10": table([(int(p), won, games) for p, won, games in paths])})
    return ('<script type="qwik/json">{"no": 1}</script><p>Summoner Spells</p>'
            f'<script type="qwik/json">{json.dumps({"refs": {}, "objs": objs})}</script><script>1</script>')


def page(url: str) -> bytes:
    """Like ugg_data._get_bytes, for ProBuilds pages and item pictures."""
    if "/champions/details/" in url:
        name = next(c["name"] for c in CHAMPIONS if c["id"] == url.rsplit("/", 1)[1])
        return probuilds_page(name, styles=name in STYLES).encode()
    if url.startswith("https://lolalytics.com/lol/"):
        slug = url.split("/")[4]
        if "?lane=" in url:  # the pages for summoner spells
            name = slug + (f"/{url.split('/')[6]}" if "/vs/" in url else "")
            name += " top" if "vslane=top" in url and f"{name} top" in TAKEN else ""
            if name not in TAKEN:
                raise NotFound(url)
            return spells_page(taken(name), *skilled(name)).encode()
        if slug not in DEALT:
            raise NotFound(url)
        return lolalytics_page(*DEALT[slug]).encode()
    if url.startswith("https://mid.gg/"):
        path = url[len("https://mid.gg"):]
        if path == "/streamers":
            return "".join(f'<a href="/streamer/{slug}"><img alt="{name} avatar"><span>Twitch</span><b>{name}</b><span>{n:,} VODs</span></a>'
                           for slug, name, n in [*MID_PLAYERS, ("agurin", "agurin", 611), ("loltyler1", "loltyler1", 7248)]).encode()
        if path in ("/streamer/raidergo", "/streamer/agurin"):
            return (b'<a href="https://www.twitch.tv/x">Twitch</a><a href="/lol/profile/euw/RaiderGO-TWTV1">EUW profile</a>' if "raidergo" in path
                    else b'<a href="https://mid.gg/lol/profile/euw/EMPEROR%20AGURIN-ROYAL">EUW profile</a>')
        if path in MID_PAGES:
            return mid_page(path).encode()
        raise NotFound(url)
    raise OSError(f"not here: {url}")


# MID.GG: address -> [(lane heading, line with the number of games, runes, trees, core items)]
SURGE = ["Stormraider's Surge", "Nimbus Cloak", "Celerity", "Gathering Storm", "Triumph", "Legend: Alacrity"]
MID_PAGES = {
    "/champion/Darius": [("Top", "52,161 ranked games, 49% win rate", SURGE, "Sorcery / Precision",
                          ["Youmuu's Ghostblade", "Dead Man's Plate", "Death's Dance"]),
                         ("Jungle", "9,482 ranked games, 51% win rate", SURGE, "Sorcery / Precision",
                          ["Youmuu's Ghostblade", "Dead Man's Plate", "Death's Dance"])],
    "/streamer/raidergo/Darius": [
        ("Most played setup", "195 of 229 games · 58% win rate", SURGE, "Sorcery / Precision",
         ["Youmuu's Ghostblade", "Dead Man's Plate", "Death's Dance"]),
        ("Alternative setup", "26 of 229 games · 65% win rate",
         ["Conqueror", "Triumph", "Legend: Alacrity", "Last Stand", "Nimbus Cloak", "Celerity"], "Precision / Sorcery",
         ["Stridebreaker", "Death's Dance"])],
    "/streamer/agurin/Elise": [
        ("Most played setup", "149 of 229 games · 60% win rate",
         ["Stormraider's Surge", "Nimbus Cloak", "Transcendence", "Waterwalking", "Legend: Alacrity", "Cut Down"], "Sorcery / Precision",
         ["Lich Bane", "Shadowflame", "Rabadon's Deathcap"]),
        ("Alternative setup", "28 of 229 games · 46% win rate",
         ["Stormraider's Surge", "Nimbus Cloak", "Transcendence", "Waterwalking", "Legend: Haste", "Cut Down"], "Sorcery / Precision",
         ["Lich Bane", "Stormsurge", "Shadowflame"])],
}
MID_PLAYERS = [("euwxyz", "EUWXYZ", 396), ("raidergo", "RaiderGO", 222)]


def mid_page(path: str) -> str:
    def named(names):
        return "".join(f'<div><img src="https://cdn.example/x.webp" alt="{n}"><span>{n}</span></div>' for n in names)
    out = [f"<h3>{head}</h3><p>{line}</p><p>Runes</p>{named(runes)}<p>{trees}</p><p>Core items</p>{named(items)}"
           for head, line, runes, trees, items in MID_PAGES[path]]
    champ = path.rsplit("/", 1)[1]
    # like the real page: pictures at the top, then the list, with a second link only for those with their own page
    others = [("broxah", "Broxah", 4), ("sponge", "Sponge", 1)]
    links = ("".join(f'<a href="https://mid.gg/streamer/{slug}{own}"><img alt=""></a>' for slug, own in
                     [*((slug, f"/{champ}") for slug, _name, _n in MID_PLAYERS), ("broxah", "")])
             + "<h2>30 streamers</h2><h2>Streamers who play it</h2>"
             + "".join(f'<div><a href="https://mid.gg/streamer/{slug}"><img alt="{name} avatar"><span>Twitch</span><b>{name}</b></a>'
                       + (f'<a href="https://mid.gg/streamer/{slug}/{champ}">{n} {champ} VODs</a>' if own else
                          f'<span>{n} {champ} VOD{"s" if n > 1 else ""}</span>') + "<span>Master</span></div>"
                       for own, group in ((True, MID_PLAYERS), (False, others)) for slug, name, n in group)
             ) if path.startswith("/champion/") else ""
    return ("<html><head><title>MID.GG</title></head><body><nav><a href='/streamers'>Streamers</a></nav>" + "".join(out) + links
            + f'<div>Victory vs Fiora <a href="/streamer/raidergo/vod/296">Watch game</a></div><a href="/champion/{champ}/vs/Garen">Garen</a></body></html>')


DEEPLOL_RAW = json.loads((FIXTURES / "deeplol.json").read_text(encoding="utf-8"))  # real answers, shortened
NO_SUCH_MATCH = DEEPLOL_RAW["no_such_match"]


class FakeDeepLol:
    """DeepLoL's data service. accounts: (server, Riot ID) -> (tag or None, [(champion, keystone page, items bought)] newest first)."""

    def __init__(self, now: float = 1_798_000_000.0):
        self.now, self.accounts, self.requests, self.down = now, {}, [], False
        self.main: dict[tuple[str, str], list[tuple]] = {}  # (server, champion) -> [(Riot ID, name, "pro"/"Streamer", games)]
        self.pro_matches: dict[str, tuple] = {}  # a match on ProBuilds -> (Riot ID, champion, keystone page, items bought)
        surge = [RUNE[r] for r in SURGE]
        conqueror = [RUNE[r] for r in ("Conqueror", "Triumph", "Legend: Alacrity", "Last Stand", "Nimbus Cloak", "Celerity")]
        lethality = ["Doran's Blade", "Boots", "Youmuu's Ghostblade", "Boots of Swiftness", "Death's Dance", "Dead Man's Plate"]
        bruiser = ["Doran's Shield", "Boots", "Stridebreaker", "Plated Steelcaps", "Sterak's Gage"]
        self.add("KR", "RaiderGO#R1GO", None, [("Darius", surge, lethality)] * 9 + [("Kayle", surge, lethality)] * 3 + [("Darius", conqueror, bruiser)] * 3)
        self.add("EUW1", "EMPEROR AGURIN#ROYAL", ("Agurin", "Streamer", "NNO"), [("Elise", surge, lethality)] * 4)
        self.add("KR", "JUGKING#kr", ("Canyon", "Pro", "GEN"), [("Darius", conqueror, bruiser)] * 6)

    def add(self, server, riot_id, tag, games) -> None:
        self.accounts[server, riot_id] = (tag, games)

    def _played(self, riot_id: str, number: int) -> tuple:
        tag, games = next(x for (_server, rid), x in self.accounts.items() if rid == riot_id)
        n = len(games) - number
        return (tag, n, *games[n])

    def __call__(self, url: str):
        self.requests.append(url)
        if self.down:
            raise OSError("503")
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        what = urlsplit(url).path
        if what == "/summoner/summoner":
            tag, _games = self.accounts.get((q["platform_id"], f"{q['riot_id_name']}#{q['riot_id_tag_line']}"), (None, None))
            if _games is None:
                return {"summoner_basic_info_dict": {}}
            name, status, team = tag or ("", "", "")
            return {"summoner_basic_info_dict": {
                "puu_id": f"puu-{q['riot_id_name']}", "level": 100, "riot_id_name": q["riot_id_name"], "riot_id_tag_line": q["riot_id_tag_line"],
                "pro_streamer_info_dict": {"name": name, "status": status, "pro_team_al": team, "twitch": "-", "pro_streamer_info_list": []}}}
        if what == "/match/matches":
            (_server, riot_id), (_tag, games) = next(x for x in self.accounts.items() if q["puu_id"] == "puu-" + x[0][1].split("#")[0])
            ids = list(range(len(games)))  # like the real one, it doesn't filter by champion
            ids = ids[int(q["offset"]):int(q["offset"]) + int(q["count"])]
            return {"match_id_list": [{"match_id": f"{riot_id}_{len(games) - n}", "match_creation_time": int(self.now - 3600 * n)} for n in ids],
                    "match_json_list": []}
        if what == "/champion/mastery_rank":
            name = next((c["name"] for c in CHAMPIONS if c["key"] == int(q["champion_id"])), "")
            return {"data_list": [{"champion_id": int(q["champion_id"]), "riot_id_name": rid.split("#")[0], "riot_id_tag_line": rid.split("#")[1],
                                   "pro_streamer": status, "name": who, "team_as": "", "lane": "Top", "play_rate": .8, "games": games,
                                   "puu_id": f"puu-{rid.split('#')[0]}"} for rid, who, status, games in self.main.get((q["platform_id"], name), [])]}
        if what == "/summoner/strm_pro_info":
            mine = [(server, *rid.split("#")) for (server, rid), (tag, _g) in self.accounts.items()
                    if tag and tag[0].lower() == q["name"].lower() and tag[1].lower() == q["status"]]
            return {"name": q["name"] if mine else "", "account_list": [
                {"riot_id": n, "riot_tag": t, "platform_id": s, "last_game_date": self.now, "puu_id": f"puu-{n}"} for s, n, t in mine]}
        if q["match_id"] in self.pro_matches:
            riot_id, champion, page_, bought = self.pro_matches[q["match_id"]]
            tag, n = None, 1
        elif q["match_id"].split("_")[0] in ("KR", "EUW1") and "#" not in q["match_id"]:
            return NO_SUCH_MATCH
        else:
            riot_id, number = q["match_id"].rsplit("_", 1)
            tag, n, champion, page_, bought = self._played(riot_id, int(number))

        def player(side, position, champ, who, account_name, tag_line, items=(), runes=page_):
            ids = [ITEM[i] for i in items]
            return {"puu_id": f"puu-{account_name}", "pro_streamer_status": who[1].lower() if who else "", "pro_streamer_name": who[0] if who else "",
                    "pro_team_al": who[2] if who else "", "champion_id": CHAMP[champ]["key"], "side": side, "position": position,
                    "rune_detail_dict": {**{f"perk_{k}": r for k, r in enumerate(runes)}, "stat_perk_0": 5005, "stat_perk_1": 5008, "stat_perk_2": 5001},
                    "item_seq_list": [{"minute": 3 * k, "item_id": i, "type": "ITEM_PURCHASED"} for k, i in enumerate(ids)],
                    "final_item_dict": {**{f"item_{k}": i for k, i in enumerate(reversed(ids[2:]))}, "item_5": 0, "item_6": 3340, "mythic": 0, "quest_item": 1220},
                    "is_win": n % 3 > 0, "riot_id_name": account_name, "riot_id_tag_line": tag_line}
        name, tag_line = riot_id.split("#")
        return {"match_basic_dict": {"match_id": q["match_id"], "queue_id": 420, "map_id": 11, "is_remake": False, "game_duration": 1800,
                                     "creation_timestamp": self.now - 3600 * n, "game_version": "16.24"},
                "participants_list": [player("BLUE", "Jungle", "Lee Sin", ("Oner", "Pro", "T1"), "oner acc", "KR1"),
                                      player("BLUE", "Top", champion, tag, name, tag_line, bought),
                                      player("RED", "Jungle", "Vi", None, "someone", "123"),
                                      player("RED", "Top", "Aatrox", ("Morttheus", "Pro", "-"), "mort", "KR2", ["Trinity Force"])]}


def with_builds(fetch, deeplol=None):
    """fake_ugg's fetch, plus the item list and build files."""
    names = {c["key"]: c["name"] for c in CHAMPIONS}

    deeplol = deeplol or FakeDeepLol()

    def both(url: str):
        if url.startswith("https://b2c-api-cdn.deeplol.gg/"):
            return deeplol(url)
        if url.endswith("/item.json"):
            return ITEMS_RAW
        if "/data/en_US/champion/" in url:
            champ = url.rsplit("/", 1)[1].removesuffix(".json")
            if champ not in ABILITIES_RAW:
                raise NotFound(url)
            return {"data": {champ: ABILITIES_RAW[champ]}}
        if url.endswith("/summoner.json"):
            return {"data": {f"Summoner{k}": {"cooldown": [n]} for k, n in COOLDOWNS.items()}}
        if url.endswith("/runesReforged.json"):
            return RUNES_RAW
        if "/overview/" in url:
            name = names[int(url.split("/")[-2])]
            return overview(name, ROLE_KEY[name])
        return fetch(url)
    return both


# ------------------------------------------------------------------ Riot's in-game data

SPELL_OF = {"TOP": "SummonerTeleport", "JUNGLE": "SummonerSmite", "MIDDLE": "SummonerDot", "BOTTOM": "SummonerHeal", "UTILITY": "SummonerDot"}


COOLDOWNS = {"Barrier": 180, "Boost": 240, "Dot": 180, "Exhaust": 240, "Flash": 300, "Haste": 240, "Heal": 240, "Smite": 15, "Teleport": 300}


def summoner_spell(key: str) -> dict:
    return {"displayName": f"translated {key}", "rawDescription": f"GeneratedTip_SummonerSpell_{key}_Description",
            "rawDisplayName": f"GeneratedTip_SummonerSpell_{key}_DisplayName"}


def game_data(me: str, allies: list[tuple], enemies: list[tuple], gold: float = 500, seconds: float = 60, map_number: int = 11,
              keystone: str = "Conqueror") -> dict:
    """allies (you included) and enemies: (champion, position, [item names]), maybe with (level, minions, kills, deaths)."""
    def player(team, n, name, position, items, stats=None):
        level, minions, kills, deaths = stats or (1 + int(seconds // 90), 0, 0, 0)
        return {"championName": f"translated {name}", "rawChampionName": f"game_character_displayname_{CHAMP[name]['id']}",
                "riotId": f"{team}{n}#EUW", "summonerName": f"{team}{n}#EUW", "team": team, "position": position, "level": level,
                "isBot": False, "isDead": False, "scores": {"kills": kills, "deaths": deaths, "assists": 0, "creepScore": minions},
                "runes": {"keystone": {"displayName": keystone, "id": RUNE[keystone]}, "primaryRuneTree": {"id": 8000}, "secondaryRuneTree": {"id": 8400}},
                "summonerSpells": {"summonerSpellOne": summoner_spell("SummonerFlash"),
                                   "summonerSpellTwo": summoner_spell(SPELL_OF.get(position, "SummonerDot"))},
                "items": [{"itemID": ITEM[i], "displayName": i, "slot": k, "count": 1, "price": 1} for k, i in enumerate(items)]}
    players = [player("ORDER", n, *p) for n, p in enumerate(allies)] + [player("CHAOS", n, *p) for n, p in enumerate(enemies)]
    mine = next(p for p in players if p["rawChampionName"].endswith("_" + CHAMP[me]["id"]))
    return {"activePlayer": {"riotId": mine["riotId"], "summonerName": mine["summonerName"], "currentGold": gold, "level": mine["level"],
                             "fullRunes": {"generalRunes": [{"displayName": n, "id": RUNE[n]} for n in (keystone, "Triumph", "Second Wind")]}},
            "allPlayers": players, "events": {"Events": []},
            "gameData": {"gameMode": "CLASSIC", "gameTime": seconds, "mapNumber": map_number, "mapName": f"Map{map_number}"}}


class FakeGame:
    """The game's own local server: nothing there until `data` is set, like while the game loads."""

    def __init__(self, certfile: str | None = None):
        self.data = None
        game = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                ok = game.data is not None and self.path == "/liveclientdata/allgamedata"
                body = json.dumps(game.data if ok else {"httpStatus": 404}).encode()
                self.send_response(200 if ok else 404)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        if certfile:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(certfile)
            self.server.socket = ctx.wrap_socket(self.server.socket, server_side=True)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
