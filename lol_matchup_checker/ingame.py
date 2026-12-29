"""What's happening in the running game: who plays what, and what everyone has bought.

Read from the "Live Client Data API" that the game itself offers on this PC while you play (and only
then), https://127.0.0.1:2999. It shows what you can see on the scoreboard, nothing more.
"""

from __future__ import annotations

import http.client
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from .data import Lane
from .lcu import Credentials, Http
from .live import SPELL_NAMES, position_lane

PATH = "/liveclientdata/allgamedata"
EVERY_SECONDS = 2.0
SUMMONERS_RIFT = 11
LOST_AFTER = 3  # times without an answer in a row


@dataclass
class GamePlayer:
    champion: str  # Riot's id for it in lower case, e.g. "monkeyking"
    lane: Lane | None
    items: list[int]
    me: bool = False
    keystone: int = 0
    riot_id: str = ""
    level: int = 0
    spells: tuple[str, ...] = ()  # summoner spells; one that was upgraded has a "+" after it
    trees: tuple[int, ...] = ()  # both rune trees (of the runes themselves, the game only shows the keystone)
    runes: tuple[int, ...] = ()  # all of them, only known for you
    streak: int = 0  # kills since the last death, only worked out for you
    earned: int = 0  # gold from minions, kills and assists, roughly (the game only shows your own gold)


@dataclass
class Game:
    allies: list[GamePlayer]  # you included
    enemies: list[GamePlayer]
    gold: int
    seconds: float  # the game's own clock, when it was read
    read_at: float = 0.0  # time.monotonic() at that moment
    over: bool = False  # a nexus fell
    lost: bool = False  # it doesn't answer any more: this is the last that was seen

    @property
    def clock(self) -> float:
        """The game's clock now."""
        return self.seconds + time.monotonic() - self.read_at

    @property
    def me(self) -> GamePlayer | None:
        return next((p for p in self.allies if p.me), None)

    @property
    def opponent(self) -> GamePlayer | None:
        """Whoever has your role in the other team."""
        me = self.me
        return next((p for p in self.enemies if p.lane == me.lane), None) if me and me.lane else None


def _earned(scores) -> int:
    s = scores if isinstance(scores, dict) else {}
    return round(21 * float(s.get("creepScore") or 0) + 300 * int(s.get("kills") or 0) + 100 * int(s.get("assists") or 0))


def _streak(raw, me: dict) -> int:
    """Your kills since you last died, from the game's list of everything that happened. 0 if that list
    doesn't agree with the scoreboard, so it's never a wrong number."""
    names = {me.get("riotId"), me.get("summonerName"), me.get("riotIdGameName"), str(me.get("riotId") or "").rpartition("#")[0]} - {None, ""}
    kills = deaths = streak = 0
    for e in (raw.get("events") or {}).get("Events") or ():
        if e.get("EventName") == "ChampionKill":
            if e.get("VictimName") in names:
                deaths, streak = deaths + 1, 0
            elif e.get("KillerName") in names:
                kills, streak = kills + 1, streak + 1
    scores = me.get("scores") or {}
    if (kills, deaths) == (int(scores.get("kills") or 0), int(scores.get("deaths") or 0)):
        return streak
    return 0 if scores.get("deaths") else int(scores.get("kills") or 0)  # never died: then it's all of them


def _spells(raw) -> tuple[str, ...]:
    """Their names are translated, but not the keys: "GeneratedTip_SummonerSpell_SummonerDot_DisplayName".
    Upgraded ones have a longer key, like "SummonerSmiteAvatarOffensive"."""
    out = []
    for one in ("summonerSpellOne", "summonerSpellTwo"):
        key = str(((raw or {}).get(one) or {}).get("rawDisplayName") or "")
        m = re.search("(" + "|".join(SPELL_NAMES) + r")(\w*?)(?:_DisplayName)?$", key)
        if m:
            out.append(m[1] + ("+" if m[2] else ""))
    return tuple(out)


def read_game(raw) -> Game | None:
    """None if it's not a game on Summoner's Rift, or you're not playing in it (spectating)."""
    try:
        info, active = raw["gameData"], raw["activePlayer"]
        if int(info.get("mapNumber", 0)) != SUMMONERS_RIFT:
            return None
        ids = {active.get("riotId"), active.get("summonerName")} - {None, ""}
        mine = tuple(int(x["id"]) for x in (active.get("fullRunes") or {}).get("generalRunes") or () if x.get("id"))
        players = []
        for p in raw["allPlayers"]:
            champion = str(p.get("rawChampionName") or "").rsplit("displayname_", 1)[-1] or str(p.get("championName", ""))
            items = [int(i["itemID"]) for i in sorted(p.get("items") or [], key=lambda i: i.get("slot", 0))
                     for _ in range(max(1, int(i.get("count", 1))) if int(i.get("count", 1)) <= 3 else 1)]
            players.append((p.get("team"), GamePlayer(champion.lower(), position_lane(p.get("position")), items,
                                                      bool(ids & {p.get("riotId"), p.get("summonerName")}),
                                                      int(((p.get("runes") or {}).get("keystone") or {}).get("id") or 0),
                                                      "" if p.get("isBot") else str(p.get("riotId") or ""),
                                                      int(p.get("level") or 0), _spells(p.get("summonerSpells")),
                                                      tuple(int(t["id"]) for k in ("primaryRuneTree", "secondaryRuneTree")
                                                            if (t := (p.get("runes") or {}).get(k)) and t.get("id")),
                                                      mine if ids & {p.get("riotId"), p.get("summonerName")} else (),
                                                      _streak(raw, p) if ids & {p.get("riotId"), p.get("summonerName")} else 0,
                                                      _earned(p.get("scores")))))
        team = next(t for t, p in players if p.me)
        return Game([p for t, p in players if t == team], [p for t, p in players if t != team],
                    int(active.get("currentGold") or 0), float(info.get("gameTime") or 0), time.monotonic(),
                    any(e.get("EventName") == "GameEnd" for e in (raw.get("events") or {}).get("Events") or ()))
    except (KeyError, TypeError, ValueError, StopIteration, AttributeError):
        return None


class GameWatcher:
    """While a game runs, calls on_game(Game) from its own thread every time something was bought or
    your gold changed noticeably, with `lost` when it stops answering, and on_game(None) after stop()."""

    def __init__(self, on_game: Callable[[Game | None], None], port: int | None = None, protocol: str = "https"):
        self.on_game = on_game
        port = port or int(os.environ.get("LMC_GAME_PORT") or 2999)
        self.creds = Credentials(port, "", os.environ.get("LMC_GAME_PROTOCOL") or protocol)
        self._stop: threading.Event | None = None

    def start(self) -> None:
        if self._stop is None:
            self._stop = threading.Event()
            threading.Thread(target=self._run, args=(self._stop,), daemon=True, name="game").start()

    def stop(self) -> None:
        if self._stop:
            self._stop.set()
            self._stop = None

    def _run(self, stop: threading.Event) -> None:
        http_, last, started = Http(self.creds, timeout=3.0), None, 0.0
        shown, misses = None, 0
        try:
            while not stop.is_set():
                try:
                    game = read_game(http_.get(PATH))
                except (OSError, ValueError, http.client.HTTPException, KeyError, TypeError, AttributeError):  # still loading, or just ended
                    game = None
                if game and not stop.is_set():
                    # gold comes in all the time: only every 50 matters
                    lane = [(p.level, p.earned // 100) for p in (game.me, game.opponent) if p]
                    seen = ([(p.champion, p.lane, p.items, p.spells) for p in game.allies + game.enemies], lane, game.gold // 50, game.seconds < 90, game.over, game.me and game.me.streak)
                    misses = 0
                    begin = game.read_at - game.seconds  # moves if the game was paused
                    if seen != last or abs(begin - started) > 1:
                        last, started, shown = seen, begin, game
                        self.on_game(game)
                elif shown and not shown.lost:
                    misses += 1
                    if misses >= LOST_AFTER and not stop.is_set():
                        shown, last = replace(shown, lost=True), ()  # whatever comes next is news again
                        self.on_game(shown)
                stop.wait(EVERY_SECONDS)
        finally:
            http_.close()
            if last is not None:
                self.on_game(None)
