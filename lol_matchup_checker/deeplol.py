"""Pros and streamers, and their latest matches, from DeepLoL.gg.

DeepLoL knows which accounts belong to pros and streamers, and has every match in detail: runes, and the
items in the order they were bought. These requests are used, all plain JSON:
    summoner/summoner    a Riot ID -> the account, and whose it is
    match/matches        an account -> its latest matches (only their ids; asking for one champion doesn't work)
    match/match-cached   a match -> all ten players
    champion/mastery_rank    a champion and a server -> the high-ranked players who mainly play it
    summoner/strm_pro_info   the name of a pro or streamer -> their accounts

Every match shows more tagged players, so the list of known pros and streamers (`People`) grows by itself.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import quote

API = "https://b2c-api-cdn.deeplol.gg"
SERVERS = {"EUW": "EUW1", "EUNE": "EUN1", "KR": "KR", "NA": "NA1", "TR": "TR1", "BR": "BR1", "LAN": "LA1", "LAS": "LA2", "JP": "JP1",
           "OCE": "OC1", "RU": "RU", "VN": "VN2", "TW": "TW2", "SG": "SG2", "ME": "ME1"}
RIFT_QUEUES = {400, 420, 430, 440, 480, 490, 700}
WANTED_GAMES = 15  # latest games on the champion
MAINS_ON = ("KR", "EUW1", "NA1", "BR1", "VN2")  # the servers it has lists of mains for
MATCHES_AT_ONCE = 20
PAGES = 3  # look through a player's latest 60 matches, at most
KEEP_GAMES = 150
# to start the list with, if nobody is known yet
FIRST = [("KR", "RaiderGO", "R1GO"), ("EUW1", "EMPEROR AGURIN", "ROYAL")]

_pool: ThreadPoolExecutor | None = None


def _threads() -> ThreadPoolExecutor:
    global _pool
    if _pool is None:
        _pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="deeplol")
    return _pool


@dataclass(frozen=True)
class Account:
    platform: str  # "EUW1"
    name: str
    tag: str

    @property
    def riot_id(self) -> str:
        return f"{self.name}#{self.tag}"

    @property
    def key(self) -> str:
        return f"{self.platform}:{self.riot_id}".lower()


def account(text: str, platform: str) -> Account | None:
    """"RaiderGO#R1GO" -> an account."""
    name, _hash, tag = text.strip().rpartition("#")
    return Account(platform, name.strip(), tag.strip()) if name.strip() and tag.strip() else None


@dataclass
class RecentGame:
    id: str
    time: float
    champion: int
    versus: int
    won: bool
    runes: list[int]
    shards: list[int]
    items: list[int]  # in the order they were bought


@dataclass
class Person:
    """A pro or streamer DeepLoL knows."""
    name: str
    status: str = ""  # "Pro" or "Streamer"
    team: str = ""
    accounts: list[list[str]] = field(default_factory=list)  # [platform, name, tag]
    champions: dict[str, int] = field(default_factory=dict)  # champion id -> in how many of the matches read


# ------------------------------------------------------------------ reading the answers

def _tag(d: dict, status_key: str, name_key: str) -> tuple[str, str, str] | None:
    name = str(d.get(name_key) or "").strip()
    status = str(d.get(status_key) or "").strip().lower()
    team = str(d.get("pro_team_al") or "").strip()
    if name in ("", "-") or status in ("", "-"):
        return None
    return name, "Streamer" if status.startswith("st") else "Pro", "" if team == "-" else team


def read_summoner(raw) -> tuple[str, tuple[str, str, str] | None]:
    """(account id, (name, "Pro"/"Streamer", team) or None)."""
    d = raw.get("summoner_basic_info_dict") if isinstance(raw, dict) else None
    if not isinstance(d, dict) or not d.get("puu_id"):
        raise ValueError("no such player")
    return str(d["puu_id"]), _tag(d.get("pro_streamer_info_dict") or {}, "status", "name")


def read_match(raw, puuid: str) -> RecentGame | None:
    """What this player did in the match, or None if it wasn't a normal game on Summoner's Rift."""
    try:
        info = raw["match_basic_dict"]
        me = next(p for p in raw["participants_list"] if p.get("puu_id") == puuid)
        if (int(info.get("map_id", 11)) != 11 or info.get("is_remake")
                or int(info.get("queue_id", 420)) not in RIFT_QUEUES):
            return None
        rune = me.get("rune_detail_dict") or {}
        final = [int(v) for k, v in (me.get("final_item_dict") or {}).items() if k.startswith("item_") and v]
        bought = [int(i["item_id"]) for i in sorted(me.get("item_seq_list") or [], key=lambda i: i.get("minute", 0))
                  if i.get("type") == "ITEM_PURCHASED"]
        versus = next((int(p["champion_id"]) for p in raw["participants_list"]
                       if p.get("side") != me.get("side") and p.get("position") == me.get("position")), 0)
        return RecentGame(str(info["match_id"]), float(info.get("creation_timestamp") or 0), int(me["champion_id"]), versus, bool(me.get("is_win")),
                          [int(rune.get(f"perk_{n}") or 0) for n in range(6)], [int(rune.get(f"stat_perk_{n}") or 0) for n in range(3)],
                          list(dict.fromkeys(bought + final)) if not final else _kept(bought, final))
    except (KeyError, TypeError, ValueError, StopIteration, AttributeError):
        return None


def _kept(bought: list[int], final: list[int]) -> list[int]:
    """What they had in the end, in the order it was bought. (Upgraded forms, like Muramana, are never bought.)"""
    return [i for i in dict.fromkeys(bought) if i in final] + [i for i in dict.fromkeys(final) if i not in bought]


def read_played(raw, champion: int) -> RecentGame | None:
    """The same for whoever played this champion."""
    players = [p for p in (raw.get("participants_list") or []) if p.get("champion_id") == champion] if isinstance(raw, dict) else []
    return read_match(raw, players[0].get("puu_id")) if len(players) == 1 else None


def read_mains(raw, platform: str) -> list[dict]:
    """The pros and streamers among those who mainly play a champion: [{"name", "status", "team", "games", "account", "puuid"}]."""
    out = []
    for p in (raw.get("data_list") or []) if isinstance(raw, dict) else []:
        who = _tag({**p, "pro_team_al": p.get("team_as")}, "pro_streamer", "name")
        if who and p.get("riot_id_name") and p.get("riot_id_tag_line") and p.get("games"):
            out.append({"name": who[0], "status": who[1], "team": who[2], "games": int(p["games"]),
                        "account": [platform, str(p["riot_id_name"]), str(p["riot_id_tag_line"])], "puuid": str(p.get("puu_id") or "")})
    return out


def read_accounts(raw) -> list[tuple[Account, str]]:
    """The accounts of a pro or streamer, the one played last first: [(account, its id)]."""
    found = [a for a in (raw.get("account_list") or []) if a.get("riot_id") and a.get("riot_tag") and a.get("platform_id")] if isinstance(raw, dict) else []
    return [(Account(str(a["platform_id"]), str(a["riot_id"]), str(a["riot_tag"])), str(a.get("puu_id") or ""))
            for a in sorted(found, key=lambda a: -float(a.get("last_game_date") or 0))]


def tagged(raw, platform: str) -> list[tuple[tuple[str, str, str], Account, int]]:
    """The pros and streamers in a match: [((name, status, team), account, champion id)]."""
    out = []
    for p in (raw.get("participants_list") or []) if isinstance(raw, dict) else []:
        who = _tag(p, "pro_streamer_status", "pro_streamer_name")
        if who and p.get("riot_id_name") and p.get("riot_id_tag_line"):
            out.append((who, Account(platform, p["riot_id_name"], p["riot_id_tag_line"]), int(p.get("champion_id") or 0)))
    return out


# ------------------------------------------------------------------ who's who

class People:
    """Every pro and streamer seen so far. Kept on disk (through `save`)."""

    def __init__(self, saved: dict | None = None, save: Callable[[dict], None] = lambda d: None):
        self._lock = threading.Lock()
        self._save = save
        self.known: dict[str, Person] = {}
        self._owners: dict[str, Person] = {}  # Account.key -> whose it is
        for d in (saved or {}).values():
            try:
                self.known[d["name"].lower()] = p = Person(**d)
                self._owners.update({Account(*a).key: p for a in p.accounts})
            except (TypeError, KeyError, AttributeError):
                continue
        self.changed = False

    def add(self, who: tuple[str, str, str], acc: Account, champion: int = 0) -> None:
        name, status, team = who
        with self._lock:
            p = self.known.setdefault(name.lower(), Person(name))
            p.status, p.team = status or p.status, team or p.team
            entry = [acc.platform, acc.name, acc.tag]
            if entry in p.accounts:
                p.accounts.remove(entry)
            p.accounts.insert(0, entry)  # the one seen last comes first
            self._owners[acc.key] = p
            del p.accounts[8:]
            if champion:
                p.champions[str(champion)] = p.champions.get(str(champion), 0) + 1
            self.changed = True

    def has_games(self, name: str, champion: int, games: int) -> None:
        """Known to have at least this many games on a champion."""
        with self._lock:
            p = self.known.get(name.lower())
            if p and p.champions.get(str(champion), 0) < games:
                p.champions[str(champion)] = games
                self.changed = True

    def has_only(self, name: str, champion: int, games: int) -> None:
        """All their matches were read: that's how many games they really have on a champion."""
        with self._lock:
            p = self.known.get(name.lower())
            if p and p.champions.get(str(champion), 0) != games:
                p.champions[str(champion)] = games
                self.changed = True

    def save(self) -> None:
        with self._lock:
            if self.changed:
                self.changed = False
                self._save({k: dict(vars(p)) for k, p in self.known.items()})

    def accounts(self, name: str) -> list[Account]:
        p = self.known.get(name.lower())
        return [Account(*a) for a in p.accounts] if p else []

    def who(self, acc: Account) -> Person | None:
        return self._owners.get(acc.key)

    def owner(self, key: str) -> Person | None:
        """The same for a chosen player's key, "riot:<server>:<Riot ID>"."""
        return self._owners.get(key.partition(":")[2].lower())

    def playing(self, champion: int) -> list[tuple[str, int]]:
        """(name, matches seen) of who was seen on this champion."""
        with self._lock:
            found = [(p.name, p.champions[str(champion)]) for p in self.known.values() if str(champion) in p.champions]
        return sorted(found, key=lambda x: -x[1])


# ------------------------------------------------------------------ asking

class DeepLol:
    def __init__(self, fetch: Callable, people: People, clock: Callable[[], float] = time.time):
        self.fetch, self.people, self.clock = fetch, people, clock

    def summoner(self, acc: Account) -> tuple[str, tuple[str, str, str] | None]:
        puuid, who = read_summoner(self.fetch(f"{API}/summoner/summoner?riot_id_name={quote(acc.name)}"
                                              f"&riot_id_tag_line={quote(acc.tag)}&platform_id={acc.platform}"))
        if who:
            self.people.add(who, acc)
        return puuid, who

    def match_ids(self, puuid: str, platform: str, offset: int = 0) -> list[str]:
        raw = self.fetch(f"{API}/match/matches?puu_id={quote(puuid)}&platform_id={platform}&offset={offset}&count={MATCHES_AT_ONCE}"
                         f"&queue_type=ALL&champion_id=0&only_list=1&last_updated_at={int(self.clock())}")
        return [str(m["match_id"]) for m in (raw.get("match_id_list") or []) if isinstance(m, dict) and m.get("match_id")]

    def match(self, match_id: str, platform: str, without: int = 0) -> dict:
        """without: whoever played this champion isn't noted down (it's known already who that is)."""
        raw = self.fetch(f"{API}/match/match-cached?match_id={quote(match_id)}&platform_id={platform}")
        for who, acc, champion in tagged(raw, platform):
            if champion != without:
                self.people.add(who, acc, champion)
        return raw

    def mains(self, champion: int) -> list[dict]:
        """See read_mains. From every server that answers; if none does, that's an error."""
        def ask(platform: str) -> list[dict] | Exception:
            try:
                return read_mains(self.fetch(f"{API}/champion/mastery_rank?platform_id={platform}&lane=All&champion_id={champion}&cnt=100"), platform)
            except Exception as exc:  # noqa: BLE001
                return exc
        answers = list(_threads().map(ask, MAINS_ON))
        if all(isinstance(a, Exception) for a in answers):
            raise answers[0]
        found = [m for a in answers if not isinstance(a, Exception) for m in a]
        for m in found:
            self.people.add((m["name"], m["status"], m["team"]), Account(*m["account"]))
        return found

    def accounts(self, name: str) -> list[tuple[Account, str]]:
        """The accounts of a pro or streamer, by their name (see read_accounts)."""
        for status in ("pro", "streamer"):
            if found := read_accounts(self.fetch(f"{API}/summoner/strm_pro_info?name={quote(name)}&status={status}")):
                return found
        return []

    def played(self, match_ids: list[str], champion: int) -> tuple[dict[str, dict], Exception | None]:
        """What whoever was on this champion did in these matches: ({match id: RecentGame as a dict}, what went wrong)."""
        problem = None

        def ask(match_id: str) -> RecentGame | None:
            nonlocal problem
            try:
                return read_played(self.match(match_id, match_id.partition("_")[0], champion), champion)
            except Exception as exc:  # noqa: BLE001 - one match less
                problem = exc
                return None
        return {i: vars(g) for i, g in zip(match_ids, _threads().map(ask, match_ids)) if g}, problem

    def latest(self, acc: Account, champion: int, saved: dict | None = None, puuid: str = "") -> dict:
        """The account's latest games, on any champion, until there are enough on `champion`. `saved`: the result of
        the last time, so that every match is downloaded only once.
        {"puuid", "games": [RecentGame as a dict], "other": [ids that don't count], "looked": matches looked at}"""
        saved = saved or {}
        puuid = saved.get("puuid") or puuid or self.summoner(acc)[0]
        games = {g["id"]: g for g in saved.get("games", [])}
        other = set(saved.get("other", []))
        looked = 0
        for page in range(PAGES):
            ids = self.match_ids(puuid, acc.platform, page * MATCHES_AT_ONCE)
            new = [i for i in ids if i not in games and i not in other]
            for match_id, raw in zip(new, _threads().map(lambda i: self._try_match(i, acc.platform), new)):
                if raw is None:
                    continue  # try again next time
                game = read_match(raw, puuid)
                if game:
                    games[match_id] = vars(game)
                else:
                    other.add(match_id)
            looked += len(ids)
            if len(ids) < MATCHES_AT_ONCE or sum(g["champion"] == champion for g in games.values()) >= WANTED_GAMES:
                break
        newest = sorted(games.values(), key=lambda g: -g["time"])[:KEEP_GAMES]
        return {"puuid": puuid, "games": newest, "other": sorted(other)[-300:], "looked": looked}

    def _try_match(self, match_id: str, platform: str) -> dict | None:
        try:
            return self.match(match_id, platform)
        except Exception:  # noqa: BLE001 - one match less
            return None

    def get_to_know(self, enough: int = 100) -> None:
        """Find more pros and streamers: look at who was in the latest matches of some we know."""
        import random

        for _ in range(4 if len(self.people.known) < enough else 1):
            accounts = [Account(*a) for p in list(self.people.known.values()) for a in p.accounts[:1]] or [Account(*a) for a in FIRST]
            acc = random.choice(accounts)
            try:
                puuid, _who = self.summoner(acc)
                ids = self.match_ids(puuid, acc.platform)[:10]
            except Exception:  # noqa: BLE001 - renamed account etc.
                continue
            list(_threads().map(lambda i, p=acc.platform: self._try_match(i, p), ids))
        self.people.save()
