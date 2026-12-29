"""Which summoner spells to take: what players of your champion really take, in general and against each of these enemies.

LoLalytics counts how often every pair of spells is taken on a champion, also separately for the games against one
certain enemy. Jinx, for example: 5% take Cleanse, but 32% against Leona. What all enemies together change is put
together here from those numbers; the numbers that are shown are always the counted ones.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

from .data import Lane
from .live import SPELL_NAMES, SPELLS

LANES = {Lane.TOP: "top", Lane.JG: "jungle", Lane.MID: "middle", Lane.ADC: "bottom", Lane.SUP: "support"}  # LoLalytics' names
PARTNER = {Lane.ADC: Lane.SUP, Lane.SUP: Lane.ADC}
FLASH, SMITE, HEAL, EXHAUST = "SummonerFlash", "SummonerSmite", "SummonerHeal", "SummonerExhaust"
Pair = tuple[str, str]
Table = dict[Pair, tuple[float, int]]  # two spells -> (win rate, games)

FEW_GAMES = 150  # a matchup counts half with this many games
CLEARLY = 1.25  # how much more or less often than usual is worth telling
_START = '<script type="qwik/json">'


def read_spells(page: str) -> list[list]:
    """A LoLalytics page -> [[spell number, spell number, win rate, games]]. [] if there are no games."""
    start = page.rfind(_START)
    end = page.find("</script>", start)
    if start < 0 or end < 0:
        raise ValueError("no data found on the page")
    objs = json.loads(page[start + len(_START):end])["objs"]

    def get(ref):
        """Everything in this list refers to other places in it, by number (base 36)."""
        m = re.match(r"[0-9a-z]+", ref) if isinstance(ref, str) else None
        return objs[int(m[0], 36)] if m else ref
    found = False
    for o in objs:
        if not isinstance(o, dict) or "spells" not in o:
            continue
        table = get(o["spells"])
        if not isinstance(table, list):
            continue
        found, out = True, []
        for row in table:
            row = [get(x) for x in get(row)]
            if len(row) >= 4 and (m := re.match(r"^(\d+)_(\d+)$", str(row[0]))):
                out.append([int(m[1]), int(m[2]), float(row[1]), int(row[3])])
        if out:
            return out
    if not found:
        raise ValueError("no summoner spells found on the page")
    return []


def as_table(rows: list[list], lane: Lane) -> Table:
    """Only the pairs that make sense there: Smite for the jungle, and for nobody else."""
    out = {}
    for a, b, won, games in rows:
        if a in SPELLS and b in SPELLS and (11 in (a, b)) == (lane == Lane.JG):
            out[_pair(SPELLS[a][0], SPELLS[b][0])] = won, games
    return out


def _pair(a: str, b: str) -> Pair:
    return (a, b) if a == FLASH or b != FLASH and SPELL_NAMES[a] < SPELL_NAMES[b] else (b, a)


@dataclass
class Choice:
    spells: Pair
    why: str
    warning: str = ""


@dataclass
class SpellAdvice:
    choices: list[Choice]  # the first one is the suggestion
    source: str


def advise(champion: str, table: Table, against: dict[str, Table], *, partner: tuple[str, tuple[str, ...]] = ("", ())) -> SpellAdvice | None:
    """against: an enemy's name -> the table of the games against them. partner: who's in your lane with you, and their spells."""
    total = sum(g for _w, g in table.values())
    if not total:
        return None
    usual = {p: g / total for p, (_w, g) in table.items()}
    average = sum(w * g for w, g in table.values()) / total
    games = {name: sum(g for _w, g in t.values()) for name, t in against.items()}

    def share(name: str, pair: Pair) -> float:
        return against[name].get(pair, (0, 0))[1] / games[name]

    known = [n for n in against if games[n] >= 100]
    value: dict[Pair, float] = {}
    for pair, (won, played) in table.items():
        if usual[pair] < 0.01 and not any(share(n, pair) >= 0.05 for n in known) or played < min(100, 0.02 * total):
            continue
        # every enemy makes it more or less likely, the more so the more games there are to tell
        score = math.log(usual[pair])
        for n in known:
            there = (share(n, pair) * games[n] + FEW_GAMES * usual[pair]) / (games[n] + FEW_GAMES)
            score += math.log(there / usual[pair])
        better = (won - average) * played / (played + 1000)  # it wins more, too: but that has many reasons
        score += 0.08 * max(-3.0, min(3.0, better))
        score += math.log(0.3) * (HEAL in pair and HEAL in partner[1]) + math.log(0.5) * (EXHAUST in pair and EXHAUST in partner[1])
        value[pair] = score
    if not value:
        return None

    def why(pair: Pair) -> str:
        far = sorted((n for n in known if share(n, pair) >= CLEARLY * usual[pair] and share(n, pair) - usual[pair] >= 0.02
                      or share(n, pair) <= usual[pair] / CLEARLY and usual[pair] - share(n, pair) >= 0.05),
                     key=lambda n: -abs(math.log(max(share(n, pair), 0.001) / usual[pair])))[:2]
        text = f"{_percent(usual[pair])} of {champion} players take them"
        return text + (", " + " and ".join(f"{_percent(share(n, pair))} against {n}" for n in far) if far else "")

    def warning(pair: Pair) -> str:
        twice = next((s for s in (HEAL, EXHAUST) if s in pair and s in partner[1]), "")
        return f"{partner[0]} has {SPELL_NAMES[twice]} already" if twice else ""
    best = sorted(value, key=value.get, reverse=True)
    choices = [Choice(p, why(p), warning(p)) for p in best[:3] if value[p] >= value[best[0]] + math.log(0.12)]
    return SpellAdvice(choices, f"from {total:,} games (LoLalytics)")


def usual_pair(champion: str, numbers: list[int], games: int, of: int, lane: Lane) -> SpellAdvice | None:
    """Only u.gg's most played pair, if LoLalytics can't be read."""
    table = as_table([[*numbers, 0.0, games]], lane) if len(numbers) == 2 and of else {}
    return SpellAdvice([Choice(p, f"{_percent(games / of)} of {champion} players take them") for p in table], "from u.gg") if table else None


def _percent(share: float) -> str:
    return "under 1%" if share < 0.01 else f"{100 * share:.0f}%"
