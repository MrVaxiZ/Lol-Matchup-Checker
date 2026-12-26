"""Reads u.gg's own data files.

u.gg's website loads its numbers from JSON files on stats2.u.gg. There is one "matchups" file per
champion per patch, holding that champion's games against every opponent, for every region, rank
and role:

    https://stats2.u.gg/lol/1.5/matchups/<patch, e.g. 16_23>/ranked_solo_5x5/<champion id>/1.5.0.json
    {region: {rank: {role: [rows, updated_at]}}}
    row = [opponent champion id, opponent's wins, games, ...more stats]

So a whole matchup sheet is one download per champion. The format isn't documented: it was decoded
by comparing it with numbers shown on u.gg's pages. If a file can't be read: DataUnavailable.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass

from .data import Lane, patch_display, patch_internal
from .models import Matchup

BASE = "https://stats2.u.gg/lol/1.5"
DDRAGON = "https://ddragon.leagueoflegends.com"
WORLD = "12"  # region: all servers combined (the biggest block in every file)
EMERALD_PLUS = "17"  # rank: Emerald and above, u.gg's default
# (id in the matchups files, name in the tier list's address, label). Checked on real data: every
# "+" group is exactly the sum of its ranks.
RANKS = [("8", "overall", "All ranks"), ("12", "iron", "Iron"), ("7", "bronze", "Bronze"), ("6", "silver", "Silver"),
         ("5", "gold", "Gold"), ("4", "platinum", "Platinum"), ("10", "platinum_plus", "Platinum+"),
         ("16", "emerald", "Emerald"), ("17", "emerald_plus", "Emerald+"), ("3", "diamond", "Diamond"),
         ("11", "diamond_plus", "Diamond+"), ("2", "master", "Master"), ("14", "master_plus", "Master+"),
         ("13", "grandmaster", "Grandmaster"), ("1", "challenger", "Challenger")]
RANK_URLS = {rank: url for rank, url, _label in RANKS}
RANK_LABELS = {rank: label for rank, _url, label in RANKS}
ROLE_KEYS: dict[Lane, str] = {Lane.JG: "1", Lane.SUP: "2", Lane.ADC: "3", Lane.TOP: "4", Lane.MID: "5"}
ROW_OPPONENT, ROW_OPPONENT_WINS, ROW_GAMES = 0, 1, 2


class DataUnavailable(Exception):
    """u.gg's data files couldn't be used (offline, blocked, format changed...)."""


class Stopped(Exception):
    """The user pressed Stop."""


class NotFound(Exception):
    pass


_session = None
_session_lock = threading.Lock()
_pool: ThreadPoolExecutor | None = None  # its threads keep their connections, also from one run to the next


def _get_json(url: str, timeout: float = 30.0):
    return json.loads(_get_bytes(url, timeout))


def _get_bytes(url: str, timeout: float = 30.0) -> bytes:
    """Download a file. One session for the whole app: connections stay open between downloads, so
    only the first one pays for connecting. curl_cffi downloads the way Chrome does (compressed)."""
    global _session
    try:
        with _session_lock:
            if _session is None:
                from curl_cffi import requests as cffi_requests

                _session = cffi_requests.Session(impersonate="chrome")
        resp = _session.get(url, timeout=timeout)
        if resp.status_code == 404:
            raise NotFound(url)
        resp.raise_for_status()
        return resp.content
    except ImportError:  # running from source without curl_cffi
        import gzip
        import urllib.error
        import urllib.request

        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https hosts)
                body = resp.read()
                return gzip.decompress(body) if resp.headers.get("Content-Encoding") == "gzip" else body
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


def rank_block(raw, rank: str) -> dict | None:
    """One rank's part of a matchups file. Empty if nobody plays the champion there; None if the file isn't
    what we know."""
    ranks = raw.get(WORLD) if isinstance(raw, dict) else None
    if not ranks or not isinstance(ranks, dict):
        return None
    return ranks.get(rank) or {}


class MatchupFile:
    """One champion's matchups for one rank (all servers), per role."""

    def __init__(self, champion: str, raw: dict, names_by_id: dict[int, str], rank: str = EMERALD_PLUS):
        self.champion = champion
        ranks = rank_block(raw, rank)
        if ranks is None:
            raise DataUnavailable(f"unexpected data format for {champion}")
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
    """Downloads for the matchup sheet and the counter finder: always u.gg's latest numbers."""

    def __init__(self, patch: str | None = None, champions: dict[int, str] | None = None, fetch: Callable | None = None,
                 rank: str = EMERALD_PLUS, stop: threading.Event | None = None):
        self.requested_patch = patch
        self.fetch = fetch or _get_json
        self.rank = rank
        self.stop = stop or threading.Event()
        self.names_by_id: dict[int, str] = dict(champions or {})
        self.patch: str | None = None  # internal form, e.g. "16_23", once known
        self._candidates: list[str] = [patch_internal(patch)] if patch else []
        self._files: dict[str, MatchupFile] = {}

    @property
    def patch_label(self) -> str:
        return patch_display(self.patch) if self.patch else (self.requested_patch or "latest")

    @property
    def rank_label(self) -> str:
        return RANK_LABELS.get(self.rank, self.rank)

    @property
    def champion_names(self) -> list[str]:
        return sorted(self.names_by_id.values(), key=str.lower)

    def _run(self, jobs: dict, done: Callable[[object], None] = lambda key: None) -> dict:
        """Run {key: function} at the same time; {key: result}. Stop is noticed within 0.1 s."""
        global _pool
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="ugg")
        futures = {_pool.submit(fn): key for key, fn in jobs.items()}
        try:
            results, waiting = {}, set(futures)
            while waiting:
                finished, waiting = wait(waiting, timeout=0.1, return_when=FIRST_COMPLETED)
                if self.stop.is_set():
                    raise Stopped
                for f in finished:
                    results[futures[f]] = f.result()
                    done(futures[f])
            return results
        finally:
            for f in futures:
                f.cancel()  # only the ones that haven't started

    def load(self) -> None:
        """Champion names/ids from Riot's Data Dragon (unless given), and which patch to read."""
        def riot():
            versions = self.fetch(f"{DDRAGON}/api/versions.json")
            if not self.names_by_id:
                data = self.fetch(f"{DDRAGON}/cdn/{versions[0]}/data/en_US/champion.json")["data"]
                self.names_by_id = {int(c["key"]): c["name"] for c in data.values()}
            return versions[0]

        if self.names_by_id and self.requested_patch:
            return
        try:
            newest = self._run({"riot": riot})["riot"]
        except Stopped:
            raise
        except Exception as exc:
            raise DataUnavailable(f"couldn't load the champion list from Riot ({type(exc).__name__}: {exc})") from exc
        if not self.requested_patch:  # Riot's newest version, e.g. "16.23.1" -> 16_23; u.gg may need a day or two to have it
            major, minor = (int(x) for x in newest.split(".")[:2])
            self._candidates = [f"{major}_{m}" for m in range(minor, max(0, minor - 3), -1)]

    def _download(self, champion: str) -> MatchupFile:
        cid = next((cid for cid, name in self.names_by_id.items() if name == champion), None)
        if cid is None:
            raise DataUnavailable(f"unknown champion {champion}")
        last_error = "no patch to try"
        for patch in [self.patch] if self.patch else self._candidates:
            try:
                raw = self.fetch(f"{BASE}/matchups/{patch}/ranked_solo_5x5/{cid}/1.5.0.json")
            except NotFound:
                last_error = f"u.gg has no data for patch {patch_display(patch)}"
                continue
            except Exception as exc:
                raise DataUnavailable(f"couldn't download {champion}'s data ({type(exc).__name__}: {exc})") from exc
            self.patch = patch
            return MatchupFile(champion, raw, self.names_by_id, self.rank)
        raise DataUnavailable(last_error)

    def matchups(self, champions: list[str], done: Callable[[str], None] = lambda name: None) -> list[MatchupFile]:
        """These champions' files, downloaded at the same time (each one once per run)."""
        todo = [c for c in dict.fromkeys(champions) if c not in self._files]
        while todo:  # the first download settles which patch the others use
            batch, todo = (todo, []) if self.patch else (todo[:1], todo[1:])
            self._files.update(self._run({c: lambda c=c: self._download(c) for c in batch}, done))
        return [self._files[c] for c in champions]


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
