"""Live champ select: who is your lane opponent, and what should you pick?

Built for speed. When your role is known (already in the lobby, from the role you queued for),
everything needed is loaded in the background: u.gg's tier list (every champion's roles and usual
win rate, one file) and the matchups file of every champion in your pool for that role. Each pool
file holds that champion's results against *every* opponent, so when an enemy locks in, the answer
is a lookup in memory (well under a millisecond), with no download at that moment.

Files are also saved on disk (only the slice we use: world, one rank, ~1/30 of the download) and
reused for up to MAX_STALE hours, refreshed in the background after FRESH hours, so even the first
champ select after starting the app doesn't wait for the network.
"""

from __future__ import annotations

import itertools
import json
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .data import Lane, patch_display
from .models import rate
from .ugg_data import (BASE, DDRAGON, EMERALD_PLUS, RANK_URLS, WORLD, DataUnavailable, MatchupFile, NotFound, _get_json,
                       rank_block)

FRESH_HOURS = 6.0
MAX_STALE_HOURS = 24.0
MIN_NEW_PATCH_SHARE = 0.3  # newest patch has < 30% of the previous patch's games -> keep using the previous one
PRIOR_GAMES = 250  # same as the website: win rates are ranked as if 250 extra games were played at 50%
MIN_COUNTER_GAMES = 100
FEW_COUNTER_GAMES = 30  # used instead if a small rank (Iron, Master+...) has hardly anyone with 100
LEE_SIN = 64  # a champion with lots of games in every patch, to check which patch u.gg has

RANKING_ROLES = {Lane.TOP: "top", Lane.JG: "jungle", Lane.MID: "mid", Lane.ADC: "adc", Lane.SUP: "supp"}
POSITIONS = {"top": Lane.TOP, "jungle": Lane.JG, "middle": Lane.MID, "mid": Lane.MID, "bottom": Lane.ADC,
             "bot": Lane.ADC, "adc": Lane.ADC, "utility": Lane.SUP, "support": Lane.SUP}


RANKING_WINS, RANKING_GAMES = 2, 3


def decode_ranking(raw) -> dict[str, dict[str, list[int]]]:
    """u.gg's tier list file -> {lane: {champion id: [wins, games]}} (the champion's own wins)."""
    obj = raw[0] if isinstance(raw, list) and raw else raw
    if not isinstance(obj, dict):
        raise ValueError("unexpected tier list format")
    out, found = {}, 0
    for lane, key in RANKING_ROLES.items():
        rows = {}
        for e in obj.get(key) or []:
            w, g = int(e[RANKING_WINS]), int(e[RANKING_GAMES])
            if g > 0 and 0 <= w <= g:
                rows[str(int(e[0]))] = [w, g]
                found += 1
        out[lane.value] = rows
    if not found:
        raise ValueError("empty tier list")
    return out


def reliable_wr(wr: float, games: int) -> float:
    return 50 + (wr - 50) * games / (games + PRIOR_GAMES)


def position_lane(value) -> Lane | None:
    return POSITIONS.get(str(value or "").strip().lower())


# ------------------------------------------------------------------ champ select state

@dataclass
class Player:
    cell: int
    champion: int  # 0 = nothing picked (or, for the enemy team, not shown yet)
    intent: int  # hovered champion (your own team only)
    lane: Lane | None
    locked: bool
    me: bool = False
    spells: tuple[str, ...] = ()  # summoner spells, see SPELLS (the enemies' aren't shown before the game)


# Riot's number for a summoner spell -> its id and name
SPELLS = {21: ("SummonerBarrier", "Barrier"), 1: ("SummonerBoost", "Cleanse"), 14: ("SummonerDot", "Ignite"),
          3: ("SummonerExhaust", "Exhaust"), 4: ("SummonerFlash", "Flash"), 6: ("SummonerHaste", "Ghost"),
          7: ("SummonerHeal", "Heal"), 11: ("SummonerSmite", "Smite"), 12: ("SummonerTeleport", "Teleport")}
SPELL_NAMES = dict(SPELLS.values())


@dataclass
class Draft:
    my_lane: Lane | None
    me: Player | None
    allies: list[Player]
    enemies: list[Player]
    banned: set[int]
    my_ban: str = ""  # "pending" (you still have to ban), "done", or "" (no bans for you in this game)

    @property
    def enemy_ids(self) -> list[int]:
        return [p.champion for p in self.enemies if p.champion]

    @property
    def ally_picks(self) -> set[int]:
        """What your team picked or is hovering (you don't want to ban those)."""
        return {c for p in self.allies for c in (p.champion, p.intent) if c}

    @property
    def taken(self) -> set[int]:
        return {p.champion for p in self.allies + self.enemies if p.champion and not p.me}


def parse_session(session: dict) -> Draft:
    """The League client's /lol-champ-select/v1/session -> what we need from it."""
    my_cell = session.get("localPlayerCellId", -1)
    locked_cells, banned = set(), set()
    my_ban = ""
    for turn in session.get("actions") or []:
        for a in turn or []:
            if a.get("type") == "ban" and a.get("actorCellId") == my_cell:
                my_ban = "done" if a.get("completed") else "pending"
            if a.get("completed") and a.get("type") == "pick":
                locked_cells.add(a.get("actorCellId"))
            if a.get("completed") and a.get("type") == "ban" and a.get("championId"):
                banned.add(int(a["championId"]))
    bans = session.get("bans") or {}
    banned |= {int(c) for c in (bans.get("myTeamBans") or []) + (bans.get("theirTeamBans") or []) if c}

    def player(p: dict) -> Player:
        cell = p.get("cellId", -1)
        return Player(cell, int(p.get("championId") or 0), int(p.get("championPickIntent") or 0),
                      position_lane(p.get("assignedPosition")), cell in locked_cells, cell == my_cell,
                      tuple(SPELLS[n][0] for n in (p.get("spell1Id"), p.get("spell2Id")) if n in SPELLS))

    allies = [player(p) for p in session.get("myTeam") or []]
    enemies = [player(p) for p in session.get("theirTeam") or []]
    me = next((p for p in allies if p.me), None)
    return Draft(me.lane if me else None, me, allies, enemies, banned, my_ban)


def lobby_lane(lobby: dict | None) -> Lane | None:
    """The role you queued for (first choice), from /lol-lobby/v2/lobby."""
    member = (lobby or {}).get("localMember") or {}
    return position_lane(member.get("firstPositionPreference"))


def guess_lanes(enemy_ids: list[int], role_share: Callable[[int], dict[Lane, float]]) -> dict[int, dict[Lane, float]]:
    """For each enemy champion, the chance it plays each lane, given that two enemies can't share
    a lane: Darius is usually top, but if Garen already locked, Darius is probably the jungler.
    Tries every way of seating the locked enemies in distinct lanes (at most 5*4*3*2*1 = 120)."""
    lanes = list(Lane)
    ids = list(dict.fromkeys(enemy_ids))[:5]
    shares = {cid: role_share(cid) for cid in ids}
    out = {cid: {lane: 0.0 for lane in lanes} for cid in ids}
    total = 0.0
    for seats in itertools.permutations(lanes, len(ids)):
        w = 1.0
        for cid, lane in zip(ids, seats):
            w *= shares[cid].get(lane, 0.0) + 0.002  # small floor: off-role picks happen
        total += w
        for cid, lane in zip(ids, seats):
            out[cid][lane] += w
    if total:
        for cid in ids:
            for lane in lanes:
                out[cid][lane] /= total
    return out


# ------------------------------------------------------------------ the answer

@dataclass
class Row:
    champion: str
    win_rate: float  # this champion's win rate in the matchup
    games: int
    usual: float | None = None  # its usual win rate in the lane (tier list)
    in_pool: bool = False
    unavailable: str = ""  # "banned" / "taken"

    @property
    def reliable(self) -> float:
        return reliable_wr(self.win_rate, self.games)

    @property
    def vs_usual(self) -> float | None:
        return None if self.usual is None else round(self.win_rate - self.usual, 1)

    @property
    def rating(self) -> str:
        return rate(self.win_rate)


@dataclass
class BanRow:
    champion: str
    threat: float  # how far above 50% it does against your pool, on average (few games count less), in % points
    pick_rate: float  # % of games in the lane it's picked in (u.gg style: adds up to 200)
    worst: tuple[str, float]  # (your champion it beats most, that champion's win rate against it)

    @property
    def score(self) -> float:  # how much it would cost you, given how often you'd meet it
        return self.threat * self.pick_rate


@dataclass
class SafeRow:
    """A pool champion's outlook while the lane opponent isn't known yet."""
    champion: str
    win_rate: float  # expected, over everyone you could still meet
    games: int
    worst: tuple[str, float] | None  # the common opponent it does worst against, its win rate there
    unavailable: str = ""
    in_pool: bool = True

    @property
    def rating(self) -> str:
        return rate(self.win_rate)


@dataclass
class Answer:
    lane: Lane
    enemy: str | None
    enemy_chance: float = 0.0  # how sure we are that this enemy is your lane opponent
    picks: list[Row] = field(default_factory=list)  # your pool, best first
    counters: list[Row] = field(default_factory=list)  # anyone, best first
    missing: list[str] = field(default_factory=list)  # pool champions whose data isn't loaded yet
    safest: list[SafeRow] = field(default_factory=list)  # filled while your opponent isn't known in champ select
    counters_loading: bool = False
    candidates: list[tuple[str, float]] = field(default_factory=list)  # other possible lane opponents
    my_pick: str | None = None  # what you hover or locked
    bans: list[BanRow] = field(default_factory=list)
    compute_ms: float = 0.0


# ------------------------------------------------------------------ data

class Job(Future):
    """Something to load. Can be handed to more than one group of threads: the first one to get to it does it."""

    def __init__(self, fn: Callable[[], object]):
        super().__init__()
        self.fn, self.group, self._taken = fn, "", threading.Lock()

    def run(self) -> None:
        if not self._taken.acquire(blocking=False) or not self.set_running_or_notify_cancel():
            return
        try:
            result = self.fn()
        except BaseException as exc:  # noqa: BLE001 - whoever asked for it gets it
            self.set_exception(exc)
        else:
            self.set_result(result)


def failed(job: Future) -> bool:
    return job.done() and (job.cancelled() or job.exception() is not None)


def not_there(job: Future) -> bool:
    """It failed because there's no such file or page. No use trying again soon."""
    return job.done() and not job.cancelled() and isinstance(job.exception(), NotFound)


class LiveData:
    """u.gg data for live use: kept in memory, saved on disk, loaded ahead of time."""

    def __init__(self, names_by_id: dict[int, str], riot_version: str | None = None, *, fetch: Callable | None = None,
                 cache_dir: Path | None = None, clock: Callable[[], float] = time.time, rank: str = EMERALD_PLUS,
                 on_update: Callable[[], None] | None = None, log: Callable[[str], None] = lambda s: None):
        self.names_by_id = dict(names_by_id)
        self.ids_by_name = {n: i for i, n in self.names_by_id.items()}
        self.riot_version = riot_version
        self.fetch, self.clock, self.rank, self.log = fetch or _get_json, clock, rank, log
        self.on_update = on_update or (lambda: None)
        if cache_dir is None:
            from .data import app_data_dir
            cache_dir = app_data_dir() / "live"
        self.dir = cache_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.patch: str | None = None
        self.patch_note = ""
        self.files: dict[str, MatchupFile] = {}
        self.ranking: dict[Lane, dict[int, tuple[int, int]]] | None = None
        self.failed: dict[str, str] = {}
        self._chances: tuple | None = None
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        # Many jobs wait for one of the few files everything needs (the patch, items, runes). Those have threads of
        # their own, else all threads could end up waiting for a file that no thread is left to load.
        self._pools = {"shared": ThreadPoolExecutor(max_workers=4, thread_name_prefix="shared"),
                       "now": ThreadPoolExecutor(max_workers=8, thread_name_prefix="now"),
                       "later": ThreadPoolExecutor(max_workers=4, thread_name_prefix="later")}
        self.closed = False

    def set_names(self, names_by_id: dict[int, str]) -> bool:
        """Use a newer champion list. Files read with the old names are read again from disk."""
        if names_by_id == self.names_by_id:
            return False
        with self._lock:
            self.names_by_id = dict(names_by_id)
            self.ids_by_name = {n: i for i, n in self.names_by_id.items()}
            self.files.clear()
            self._jobs = {k: j for k, j in self._jobs.items() if not k.startswith("file:")}
        return True

    # ---- disk cache (only the slice we use)

    def _read(self, name: str) -> tuple[object, float] | None:
        try:
            data = json.loads((self.dir / name).read_text(encoding="utf-8"))
            return data["data"], self.clock() - float(data["saved"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _write(self, name: str, data) -> None:
        try:
            tmp = self.dir / (name + ".tmp")
            tmp.write_text(json.dumps({"saved": self.clock(), "data": data}, separators=(",", ":")), encoding="utf-8")
            tmp.replace(self.dir / name)
        except OSError:
            pass

    def _slim(self, raw: dict) -> dict:
        ranks = rank_block(raw, self.rank)
        if ranks is None:
            raise DataUnavailable("unexpected data format")
        return {WORLD: {self.rank: {role: [[r[:3] for r in entry[0]], entry[1] if len(entry) > 1 else 0]
                                    for role, entry in ranks.items() if isinstance(entry, list) and entry}}}

    # ---- one job per key, shared by everyone who asks

    def _once(self, key: str, fn: Callable[[], object], group: str = "now") -> Job:
        """group: "now", "later" (nice to have: never in the way of what's needed now) or "shared" (what other jobs
        wait for: must not wait for anything but shared jobs itself)."""
        with self._lock:
            job = self._jobs.get(key)
            if job is None or failed(job):
                job = self._jobs[key] = Job(fn)
            if not job.group or job.group == "later" and group == "now" and not job.running() and not job.done():
                job.group = group
                self._submit(job.run, group)
            return job

    def _submit(self, fn: Callable[[], object], group: str = "later") -> None:
        try:
            self._pools[group].submit(fn)
        except RuntimeError:  # closed a moment ago: nobody needs it any more
            if isinstance(job := getattr(fn, "__self__", None), Job):
                job.cancel()

    def trouble(self) -> bool:
        """Did something for the matchups fail that may work the next time?"""
        with self._lock:
            jobs = [j for k, j in self._jobs.items() if k in ("patch", "ranking") or k.startswith("file:")]
        return any(failed(j) and not not_there(j) for j in jobs)

    def unfinished(self) -> bool:
        """Is anything still loading, or did anything fail?"""
        with self._lock:
            return any(not j.done() or failed(j) for j in self._jobs.values())

    # ---- patch

    def _riot_minor(self) -> tuple[int, int]:
        version = self.riot_version or self.fetch(f"{DDRAGON}/api/versions.json")[0]
        major, minor = (int(x) for x in version.split(".")[:2])
        return major, minor

    def _total_games(self, raw: dict) -> int:
        ranks = rank_block(raw, self.rank) or {}
        return sum(r[2] for entry in ranks.values() if isinstance(entry, list) and entry for r in entry[0])

    def _resolve_patch(self) -> str:
        cached = self._read(f"patch_{self.rank}.json")
        if cached and cached[1] < FRESH_HOURS * 3600:
            data = cached[0]
            self.patch, self.patch_note = data["patch"], data.get("note", "")
            return self.patch
        major, minor = self._riot_minor()
        newest = newest_raw = None
        for m in range(minor, max(0, minor - 4), -1):
            patch = f"{major}_{m}"
            try:
                raw = self.fetch(f"{BASE}/matchups/{patch}/ranked_solo_5x5/{LEE_SIN}/1.5.0.json")
            except NotFound:
                if newest:
                    break
                continue
            if newest is None:
                newest, newest_raw = patch, raw
                continue
            share = self._total_games(newest_raw) / max(1, self._total_games(raw))
            if share < MIN_NEW_PATCH_SHARE:
                self.patch_note = (f"patch {patch_display(newest)} is new ({round(100 * share)}% of the games so far): "
                                   f"using {patch_display(patch)}")
                self.patch = patch
                break
            break
        if newest is None:
            raise OSError("u.gg has no data for the latest patches")
        if self.patch is None:
            self.patch = newest
        self._write(f"patch_{self.rank}.json", {"patch": self.patch, "note": self.patch_note})
        self._drop_old_patches()
        return self.patch

    def _drop_old_patches(self) -> None:
        """Saved files of earlier patches are never read again. Everything else (players' matches, say) stays."""
        for path in self.dir.glob("*_*_*.json"):  # m_16_23_17_122.json, ranking_16_23_17.json, build_16_23_17_122.json
            if path.name.startswith(("m_", "ranking_", "build_")) and f"_{self.patch}_" not in path.name:
                try:
                    path.unlink()
                except OSError:
                    pass

    def patch_ready(self) -> Future:
        return self._once("patch", self._resolve_patch, "shared")

    @property
    def patch_label(self) -> str:
        return patch_display(self.patch) if self.patch else "…"

    # ---- tier list

    def _load_ranking(self):
        patch = self.patch_ready().result()
        name = f"ranking_{patch}_{self.rank}.json"
        cached = self._read(name)
        if cached and cached[1] < MAX_STALE_HOURS * 3600:
            self.ranking = self._decode_ranking(cached[0])
            if cached[1] > FRESH_HOURS * 3600:
                self._submit(lambda: self._download_ranking(patch, name))
            return self.ranking
        return self._download_ranking(patch, name)

    def _download_ranking(self, patch: str, name: str):
        raw = self.fetch(f"{BASE}/champion_ranking/world/{patch}/ranked_solo_5x5/{RANK_URLS[self.rank]}/1.5.0.json")
        slim = decode_ranking(raw)
        self.ranking = self._decode_ranking(slim)
        self._write(name, slim)
        self.on_update()
        return self.ranking

    @staticmethod
    def _decode_ranking(slim: dict) -> dict[Lane, dict[int, tuple[int, int]]]:
        return {Lane(lane): {int(cid): (w, g) for cid, (w, g) in rows.items()} for lane, rows in slim.items()}

    def tier_list(self) -> Future:
        return self._once("ranking", self._load_ranking)

    def role_share(self, cid: int) -> dict[Lane, float]:
        """How often this champion is played in each lane (from the tier list, else its own file)."""
        games: dict[Lane, int] = {}
        if self.ranking:
            games = {lane: rows.get(cid, (0, 0))[1] for lane, rows in self.ranking.items()}
        if not sum(games.values()):
            f = self.files.get(self.names_by_id.get(cid, ""))
            games = f.games_by_lane() if f else {}
        total = sum(games.values())
        return {lane: g / total for lane, g in games.items()} if total else {lane: 0.2 for lane in Lane}

    def usual(self, lane: Lane, name: str) -> float | None:
        row = (self.ranking or {}).get(lane, {}).get(self.ids_by_name.get(name, -1))
        return round(100 * row[0] / row[1], 2) if row and row[1] else None

    # ---- matchups files

    def _load_file(self, name: str) -> MatchupFile:
        patch = self.patch_ready().result()
        cid = self.ids_by_name[name]
        key = f"m_{patch}_{self.rank}_{cid}.json"
        cached = self._read(key)
        if cached and cached[1] < MAX_STALE_HOURS * 3600:
            f = MatchupFile(name, cached[0], self.names_by_id, self.rank)
            self.files[name] = f
            if cached[1] > FRESH_HOURS * 3600:
                self._submit(lambda: self._download_file(name, patch, key))
            return f
        return self._download_file(name, patch, key)

    def _download_file(self, name: str, patch: str, key: str) -> MatchupFile:
        cid = self.ids_by_name[name]
        try:
            raw = self.fetch(f"{BASE}/matchups/{patch}/ranked_solo_5x5/{cid}/1.5.0.json")
            slim = self._slim(raw)
        except Exception as exc:
            self.failed[name] = f"{type(exc).__name__}: {exc}"
            raise
        self.failed.pop(name, None)
        f = MatchupFile(name, slim, self.names_by_id, self.rank)
        self.files[name] = f
        self._write(key, slim)
        self.on_update()
        return f

    def file(self, name: str) -> Future:
        return self._once(f"file:{name}", lambda: self._load_file(name))

    def prefetch(self, names: list[str]) -> None:
        """Start loading these champions' files (returns at once)."""
        self.tier_list()
        for n in names:
            if n in self.ids_by_name:
                self.file(n).add_done_callback(lambda f: failed(f) or self.on_update())

    def close(self) -> None:
        self.closed = True
        for pool in self._pools.values():
            pool.shutdown(wait=False, cancel_futures=True)
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            job.cancel()  # wakes up whoever waits for it

    # ---- answers (memory only: never waits for the network)

    def answer(self, lane: Lane, pool: list[str], enemy: str | None, *, draft: Draft | None = None,
               enemy_chance: float = 1.0, candidates: list[tuple[str, float]] | None = None) -> Answer:
        t0 = time.perf_counter()
        ans = Answer(lane, enemy, enemy_chance, candidates=candidates or [])
        unavailable: dict[str, str] = {}
        if draft:
            for cid in draft.banned:
                unavailable[self.names_by_id.get(cid, "")] = "banned"
            for cid in draft.taken:
                unavailable[self.names_by_id.get(cid, "")] = "taken"
        if enemy:
            enemy_file = self.files.get(enemy)
            for name in pool:
                if name == enemy:
                    continue
                f = self.files.get(name)
                m = f.win_rate_vs(lane, enemy) if f else None
                if m is None and enemy_file:
                    m = enemy_file.opponent_win_rate(lane, name)
                if m is None:
                    if f is None and enemy_file is None:
                        ans.missing.append(name)
                    continue
                ans.picks.append(Row(name, m.win_rate, m.matches, self.usual(lane, name), True, unavailable.get(name, "")))
            ans.picks.sort(key=lambda r: (bool(r.unavailable), -r.reliable))
            if enemy_file:
                pool_set = set(pool)
                opponents = enemy_file.opponents(lane)
                enough = MIN_COUNTER_GAMES if sum(o.games >= MIN_COUNTER_GAMES for o in opponents) >= 5 else FEW_COUNTER_GAMES
                for o in opponents:
                    if o.games < enough:
                        break  # sorted, most games first
                    m = enemy_file.opponent_win_rate(lane, o.name)
                    ans.counters.append(Row(o.name, m.win_rate, m.matches, self.usual(lane, o.name),
                                            o.name in pool_set, unavailable.get(o.name, "")))
                ans.counters.sort(key=lambda r: -r.reliable)
                ans.counters = ans.counters[:12]
            else:
                ans.counters_loading = True
        elif draft:
            ans.safest = self.safest_picks(lane, pool, draft)
        ans.compute_ms = (time.perf_counter() - t0) * 1000
        return ans

    def safest_picks(self, lane: Lane, pool: list[str], draft: Draft | None = None) -> list[SafeRow]:
        """For when you pick before your lane opponent: how each pool champion does on average against
        the opponents you can still meet, counting how often each one is picked. Banned champions and
        ones already in the game are left out, few games count less. Memory only, like answer()."""
        gone = {self.names_by_id.get(c, "") for c in (draft.banned | draft.taken | draft.ally_picks if draft else ())}
        banned = {self.names_by_id.get(c, "") for c in draft.banned} if draft else set()
        taken = {self.names_by_id.get(c, "") for c in draft.taken} if draft else set()
        lane_rows = (self.ranking or {}).get(lane, {})
        picked = {self.names_by_id.get(cid, ""): g for cid, (_w, g) in lane_rows.items()}
        total = sum(picked.values()) or 1
        out = []
        for name in pool:
            f = self.files.get(name)
            if not f:
                continue
            weight = value = 0.0
            games = 0
            worst: tuple[float, str, float] | None = None
            for opp, (opp_wins, g) in f.rows.get(lane, {}).items():
                w = picked.get(opp, 0) if picked else g
                if not w or opp in gone:
                    continue
                wr = 100.0 * (g - opp_wins) / g
                fair = reliable_wr(wr, g)
                weight += w
                value += w * fair
                games += g
                if 200.0 * w / total >= 2.0 and (worst is None or fair < worst[0]):  # one you'll really meet
                    worst = (fair, opp, wr)
            if weight:
                why = "banned" if name in banned else "taken" if name in taken else ""
                out.append(SafeRow(name, round(value / weight, 2), games, (worst[1], round(worst[2], 1)) if worst else None, why))
        out.sort(key=lambda r: (bool(r.unavailable), -r.win_rate))
        return out

    def ban_suggestions(self, lane: Lane, pool: list[str], draft: Draft | None = None, top: int = 3) -> list[BanRow]:
        """Who to ban: the champions that beat your pool the most, weighted by how often they're picked
        (banning a strong counter nobody plays is a wasted ban). Memory only, like answer()."""
        files = [self.files[n] for n in pool if n in self.files]
        lane_rows = (self.ranking or {}).get(lane, {})
        if not files or not lane_rows:
            return []
        total = sum(g for _w, g in lane_rows.values()) or 1
        skip = set(pool)
        if draft:
            skip |= {self.names_by_id.get(c, "") for c in draft.banned | draft.ally_picks}
        out = []
        for cid, (_w, games) in lane_rows.items():
            name = self.names_by_id.get(cid)
            pick_rate = 200.0 * games / total
            if not name or name in skip or pick_rate < 1.0:
                continue
            seen = [(f.champion, m.win_rate, m.matches) for f in files if (m := f.win_rate_vs(lane, name))]
            if not seen:
                continue
            threat = sum((50 - wr) * g / (g + PRIOR_GAMES) for _c, wr, g in seen) / len(seen)
            if threat <= 0:
                continue
            worst = min(seen, key=lambda x: x[1])
            out.append(BanRow(name, round(threat, 2), round(pick_rate, 1), (worst[0], worst[1])))
        out.sort(key=lambda r: -r.score)
        return out[:top]

    def lane_chances(self, enemy_ids: list[int]) -> dict[int, dict[Lane, float]]:
        """guess_lanes, remembered: it's asked for again on every redraw."""
        key = (tuple(enemy_ids), id(self.ranking), len(self.files) if not self.ranking else 0)
        if self._chances is None or self._chances[0] != key:
            self._chances = (key, guess_lanes(enemy_ids, self.role_share))
        return self._chances[1]

    def lane_opponent(self, draft: Draft, lane: Lane) -> tuple[str | None, float, list[tuple[str, float]]]:
        """(most likely lane opponent, chance, [(other candidate, chance)])."""
        ids = draft.enemy_ids
        if not ids:
            return None, 0.0, []
        chances = self.lane_chances(ids)
        ranked = sorted(((self.names_by_id.get(cid, str(cid)), lanes[lane]) for cid, lanes in chances.items()),
                        key=lambda x: -x[1])
        best, chance = ranked[0]
        if chance < 0.35:  # nobody locked so far looks like your lane opponent
            return None, chance, [r for r in ranked if r[1] >= 0.1]
        return best, chance, [r for r in ranked[1:] if r[1] >= 0.1]
