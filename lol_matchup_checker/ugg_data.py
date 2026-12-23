"""Reads u.gg's own data files instead of opening its web pages.

u.gg's website loads its numbers from JSON files on stats2.u.gg. There is one "matchups" file per
champion per patch, holding that champion's games against every opponent, for every region, rank
and role:

    https://stats2.u.gg/lol/1.5/matchups/<patch, e.g. 16_23>/ranked_solo_5x5/<champion id>/1.5.0.json
    {region: {rank: {role: [rows, updated_at]}}}
    row = [opponent champion id, opponent's wins, games, ...more stats]

So a whole matchup sheet is one download per champion (seconds) instead of one browser page per
matchup (minutes), and no browser or Cloudflare check is involved. The format isn't documented: it
was decoded by comparing it with numbers shown on u.gg's pages. If a file can't be read, callers
fall back to scraping the pages (DataUnavailable).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from .data import Lane, patch_display, patch_internal
from .models import Matchup

BASE = "https://stats2.u.gg/lol/1.5"
DDRAGON = "https://ddragon.leagueoflegends.com"
WORLD = "12"  # region: all servers combined (the biggest block in every file)
EMERALD_PLUS = "17"  # rank: Emerald and above, u.gg's default and what the page scraping used
ROLE_KEYS: dict[Lane, str] = {Lane.JG: "1", Lane.SUP: "2", Lane.ADC: "3", Lane.TOP: "4", Lane.MID: "5"}
ROW_OPPONENT, ROW_OPPONENT_WINS, ROW_GAMES = 0, 1, 2


class DataUnavailable(Exception):
    """u.gg's data files couldn't be used (offline, blocked, format changed...)."""


class NotFound(Exception):
    pass


def _get_json(url: str, timeout: float = 30.0):
    """GET a JSON file. Uses curl_cffi (comes with Scrapling, looks like a real Chrome) when available."""
    try:
        from curl_cffi import requests as cffi_requests

        resp = cffi_requests.get(url, impersonate="chrome", timeout=timeout)
        if resp.status_code == 404:
            raise NotFound(url)
        resp.raise_for_status()
        return resp.json()
    except ImportError:
        import urllib.error
        import urllib.request

        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https hosts)
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise NotFound(url) from exc
            raise


@dataclass
class Opponent:
    name: str
    games: int
    share: float  # % of this champion's games in the lane that were against this opponent

    @property
    def pick_rate(self) -> float:
        """Rough u.gg-style pick rate (u.gg's pick rates add up to 200%: two players per role)."""
        return 2 * self.share


class MatchupFile:
    """One champion's matchups for world / Emerald+, per role."""

    def __init__(self, champion: str, raw: dict, names_by_id: dict[int, str], rank: str = EMERALD_PLUS):
        self.champion = champion
        try:
            ranks = raw[WORLD][rank]
        except (KeyError, TypeError) as exc:
            raise DataUnavailable(f"unexpected data format for {champion} (no world / Emerald+ block)") from exc
        self.rows: dict[Lane, dict[str, tuple[int, int]]] = {}  # lane -> opponent name -> (opponent wins, games)
        for lane, key in ROLE_KEYS.items():
            entry = ranks.get(key)
            rows = entry[0] if isinstance(entry, list) and entry else []
            by_name: dict[str, tuple[int, int]] = {}
            for row in rows:
                try:
                    name = names_by_id.get(int(row[ROW_OPPONENT]))
                    wins, games = int(row[ROW_OPPONENT_WINS]), int(row[ROW_GAMES])
                except (TypeError, ValueError, IndexError) as exc:
                    raise DataUnavailable(f"unexpected row format in {champion}'s data") from exc
                if name and games > 0 and 0 <= wins <= games:
                    by_name[name] = (wins, games)
            self.rows[lane] = by_name

    def games_by_lane(self) -> dict[Lane, int]:
        return {lane: sum(g for _w, g in rows.values()) for lane, rows in self.rows.items()}

    def opponents(self, lane: Lane) -> list[Opponent]:
        """Everyone this champion met in the lane, most common first."""
        rows = self.rows.get(lane, {})
        total = sum(g for _w, g in rows.values()) or 1
        opps = [Opponent(name, games, 100.0 * games / total) for name, (_w, games) in rows.items()]
        return sorted(opps, key=lambda o: -o.games)

    def win_rate_vs(self, lane: Lane, opponent: str) -> Matchup | None:
        """This champion's win rate against `opponent` (None if they never met in this lane)."""
        row = self.rows.get(lane, {}).get(opponent)
        if row is None:
            return None
        wins, games = row
        return Matchup(self.champion, opponent, games, round(100.0 * (games - wins) / games, 2))

    def opponent_win_rate(self, lane: Lane, opponent: str) -> Matchup | None:
        """`opponent`'s win rate against this champion (what a counter list needs)."""
        row = self.rows.get(lane, {}).get(opponent)
        if row is None:
            return None
        wins, games = row
        return Matchup(opponent, self.champion, games, round(100.0 * wins / games, 2))


class UggData:
    def __init__(self, patch: str | None = None, log: Callable[[str], None] = print,
                 champions: dict[int, str] | None = None, fetch: Callable = _get_json):
        self.requested_patch = patch
        self.log = log
        self.fetch = fetch
        self.names_by_id: dict[int, str] = dict(champions or {})
        self.patch: str | None = None  # internal form, e.g. "16_23", once known
        self._candidates: list[str] = [patch_internal(patch)] if patch else []
        self._files: dict[str, MatchupFile] = {}

    @property
    def patch_label(self) -> str:
        return patch_display(self.patch) if self.patch else (self.requested_patch or "latest")

    @property
    def champion_names(self) -> list[str]:
        return sorted(self.names_by_id.values(), key=str.lower)

    async def _get(self, url: str):
        import asyncio  # only for the lists; the live screen doesn't need it

        return await asyncio.to_thread(self.fetch, url)

    async def load(self) -> None:
        """Champion names/ids from Riot's Data Dragon, and which patch to read."""
        try:
            versions = await self._get(f"{DDRAGON}/api/versions.json")
            if not self.names_by_id:
                data = (await self._get(f"{DDRAGON}/cdn/{versions[0]}/data/en_US/champion.json"))["data"]
                self.names_by_id = {int(c["key"]): c["name"] for c in data.values()}
        except Exception as exc:
            raise DataUnavailable(f"couldn't load the champion list from Riot ({type(exc).__name__}: {exc})") from exc
        if self.requested_patch:
            self._candidates = [patch_internal(self.requested_patch)]
        else:  # Riot's newest version, e.g. "16.23.1" -> 16_23; u.gg may need a day or two to have it
            major, minor = (int(x) for x in versions[0].split(".")[:2])
            self._candidates = [f"{major}_{m}" for m in range(minor, max(0, minor - 3), -1)]

    def id_of(self, name: str) -> int:
        for cid, n in self.names_by_id.items():
            if n == name:
                return cid
        raise DataUnavailable(f"unknown champion {name}")

    async def matchups(self, champion: str) -> MatchupFile:
        """The champion's matchups file (downloaded once per run)."""
        if champion in self._files:
            return self._files[champion]
        cid = self.id_of(champion)
        candidates = [self.patch] if self.patch else self._candidates
        last_error = "no patch to try"
        for patch in candidates:
            url = f"{BASE}/matchups/{patch}/ranked_solo_5x5/{cid}/1.5.0.json"
            try:
                raw = await self._get(url)
            except NotFound:
                last_error = f"u.gg has no data for patch {patch_display(patch)}"
                continue
            except Exception as exc:
                raise DataUnavailable(f"couldn't download {champion}'s data ({type(exc).__name__}: {exc})") from exc
            self.patch = patch
            self._files[champion] = MatchupFile(champion, raw, self.names_by_id)
            return self._files[champion]
        raise DataUnavailable(last_error)

    async def matchups_many(self, champions: list[str]) -> list[MatchupFile]:
        import asyncio

        if not self.patch and champions:  # the first download settles the patch for the rest
            first = [await self.matchups(champions[0])]
            return first + list(await asyncio.gather(*(self.matchups(c) for c in champions[1:])))
        return list(await asyncio.gather(*(self.matchups(c) for c in champions)))


def lane_opponents(files: list[MatchupFile], lane: Lane, min_pick_rate: float) -> list[Opponent]:
    """Opponents worth checking: those above the pick-rate cutoff for any of the champions,
    most common first (the same idea as u.gg's tier list cutoff)."""
    best: dict[str, Opponent] = {}
    for f in files:
        for o in f.opponents(lane):
            if o.name in best and best[o.name].pick_rate >= o.pick_rate:
                continue
            best[o.name] = o
    picked = [o for o in best.values() if o.pick_rate >= min_pick_rate]
    return sorted(picked, key=lambda o: (-o.pick_rate, o.name.lower()))


def best_lane(file: MatchupFile) -> tuple[Lane, dict[Lane, int]]:
    games = {lane: g for lane, g in file.games_by_lane().items() if g > 0}
    if not games:
        raise DataUnavailable(f"u.gg has no games for {file.champion} on this patch")
    return max(games, key=games.get), games


def matchup_sheet(files: list[MatchupFile], lane: Lane, opponents: list[str]
                  ) -> tuple[list[Matchup], list[tuple[str, str, str]]]:
    matchups, failures = [], []
    for f in files:
        for opp in opponents:
            if opp == f.champion:
                continue
            m = f.win_rate_vs(lane, opp)
            if m is None:
                failures.append((f.champion, opp, "no games on u.gg"))
            else:
                matchups.append(m)
    return matchups, failures
