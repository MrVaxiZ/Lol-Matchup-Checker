"""Which summoner spells to take and which skill to max first: what players of your champion really do, in general and
against each of these enemies.

LoLalytics counts how often every pair of spells is taken on a champion, also separately for the games against one
certain enemy, and the same for the order of the skills. Jinx, for example: 5% take Cleanse, but 32% against Leona. What all enemies together change is put
together here from those numbers; the numbers that are shown are always the counted ones.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Hashable
from dataclasses import dataclass, field

from .data import Lane
from .live import SPELL_NAMES, SPELLS

LANES = {Lane.TOP: "top", Lane.JG: "jungle", Lane.MID: "middle", Lane.ADC: "bottom", Lane.SUP: "support"}  # LoLalytics' names
PARTNER = {Lane.ADC: Lane.SUP, Lane.SUP: Lane.ADC}
FLASH, SMITE, HEAL, EXHAUST = "SummonerFlash", "SummonerSmite", "SummonerHeal", "SummonerExhaust"
Pair = tuple[str, str]
Table = dict[Hashable, tuple[float, int]]  # what's done (two spells, a skill order) -> (win rate, games)

FEW_GAMES = 150  # a matchup counts half with this many games
CLEARLY = 1.25  # how much more or less often than usual is worth telling
_START = '<script type="qwik/json">'


@dataclass
class Played:
    """How a champion is played in one role, in general or against one enemy."""
    spells: Table = field(default_factory=dict)  # Pair -> ...
    skills: Table = field(default_factory=dict)  # "QEW" -> ...
    paths: Table = field(default_factory=dict)  # "WQEQQRQEQE", the first ten points -> ...


def read_played(page: str) -> dict[str, list[list]]:
    """A LoLalytics page -> {"spells": [[spell number, spell number, win rate, games]], "skills": [["QEW", win rate, games]],
    "paths": [["2131141313", win rate, games]]}. Empty lists if there are no games."""
    start = page.rfind(_START)
    end = page.find("</script>", start)
    if start < 0 or end < 0:
        raise ValueError("no data found on the page")
    objs = json.loads(page[start + len(_START):end])["objs"]

    def get(ref):
        """Everything in this list refers to other places in it, by number (base 36)."""
        m = re.match(r"[0-9a-z]+", ref) if isinstance(ref, str) else None
        return objs[int(m[0], 36)] if m else ref

    def rows(ref) -> list[list]:
        table = get(ref)
        found = [[get(x) for x in get(row)] for row in table if isinstance(get(row), list)] if isinstance(table, list) else []
        return [[str(r[0]), float(r[1]), int(r[3])] for r in found if len(r) >= 4 and r[3]]
    found = False
    for o in objs:
        if not isinstance(o, dict) or "spells" not in o or not isinstance(get(o["spells"]), list):
            continue
        found, taken = True, rows(o["spells"])
        if taken:
            return {"spells": [[*map(int, m.groups()), won, games] for what, won, games in taken if (m := re.match(r"^(\d+)_(\d+)$", what))],
                    "skills": [r for r in rows(o.get("skillOrder")) if re.match(r"^[QWER]{3}$", r[0])],
                    "paths": [r for r in rows(o.get("skill10")) if re.match(r"^[1-4]{10}$", r[0])]}
    if not found:
        raise ValueError("no summoner spells found on the page")
    return {"spells": [], "skills": [], "paths": []}


def as_played(raw: dict[str, list[list]], lane: Lane) -> Played:
    return Played(as_table(raw["spells"], lane), {order: (won, games) for order, won, games in raw["skills"]},
                  {"".join("QWER"[int(n) - 1] for n in path): (won, games) for path, won, games in raw["paths"]})


def as_table(rows: list[list], lane: Lane) -> Table:
    """Only the pairs that make sense there: Smite for the jungle, and for nobody else."""
    out = {}
    for a, b, won, games in rows:
        if a in SPELLS and b in SPELLS and (11 in (a, b)) == (lane == Lane.JG):
            out[_pair(SPELLS[a][0], SPELLS[b][0])] = won, games
    return out


def _pair(a: str, b: str) -> Pair:
    return (a, b) if a == FLASH or b != FLASH and SPELL_NAMES[a] < SPELL_NAMES[b] else (b, a)


class Counted:
    """What players of a champion do, in general and against each enemy."""

    def __init__(self, champion: str, table: Table, against: dict[str, Table]):
        self.champion, self.table, self.against = champion, table, against
        self.total = sum(g for _w, g in table.values())
        self.usual = {x: g / self.total for x, (_w, g) in table.items() if g}
        self.average = sum(w * g for w, g in table.values()) / self.total if self.total else 50.0
        self.games = {name: sum(g for _w, g in t.values()) for name, t in against.items()}
        self.known = [n for n in against if self.games[n] >= 100]

    def share(self, name: str, x) -> float:
        return self.against[name].get(x, (0, 0))[1] / self.games[name]

    def ranked(self, also=lambda x: 0.0) -> list:
        """From what fits best against all of them together. Only what comes close to the first one.
        also: x -> what else speaks for it, as a logarithm."""
        value = {}
        for x, usual in self.usual.items():
            won, played = self.table[x]
            if usual < 0.01 and not any(self.share(n, x) >= 0.05 for n in self.known) or played < min(100, 0.02 * self.total):
                continue
            # every enemy makes it more or less likely, the more so the more games there are to tell
            score = math.log(usual)
            for n in self.known:
                there = (self.share(n, x) * self.games[n] + FEW_GAMES * usual) / (self.games[n] + FEW_GAMES)
                score += math.log(there / usual)
            better = (won - self.average) * played / (played + 1000)  # it wins more, too: but that has many reasons
            value[x] = score + 0.08 * max(-3.0, min(3.0, better)) + also(x)
        best = sorted(value, key=value.get, reverse=True)
        return [x for x in best[:3] if value[x] >= value[best[0]] + math.log(0.12)]

    def why(self, x, do: str) -> str:
        """"5% of Jinx players take them, 32% against Leona": only counted numbers."""
        usual = self.usual[x]
        far = sorted((n for n in self.known if self.share(n, x) >= CLEARLY * usual and self.share(n, x) - usual >= 0.02
                      or self.share(n, x) <= usual / CLEARLY and usual - self.share(n, x) >= 0.05),
                     key=lambda n: -abs(math.log(max(self.share(n, x), 0.001) / usual)))[:2]
        text = f"{_percent(usual)} of {self.champion} players {do}"
        return text + (", " + " and ".join(f"{_percent(self.share(n, x))} against {n}" for n in far) if far else "")


# ---- summoner spells

@dataclass
class Choice:
    spells: Pair
    why: str
    warning: str = ""


@dataclass
class SpellAdvice:
    choices: list[Choice]  # the first one is the suggestion
    source: str


TAKE = "take them"


def advise(champion: str, table: Table, against: dict[str, Table], *, partner: tuple[str, tuple[str, ...]] = ("", ())) -> SpellAdvice | None:
    """against: an enemy's name -> the table of the games against them. partner: who's in your lane with you, and their spells."""
    counted = Counted(champion, table, against)

    def twice(pair: Pair) -> float:
        return math.log(0.3) * (HEAL in pair and HEAL in partner[1]) + math.log(0.5) * (EXHAUST in pair and EXHAUST in partner[1])

    def warning(pair: Pair) -> str:
        spell = next((s for s in (HEAL, EXHAUST) if s in pair and s in partner[1]), "")
        return f"{partner[0]} has {SPELL_NAMES[spell]} already" if spell else ""
    choices = [Choice(p, counted.why(p, TAKE), warning(p)) for p in counted.ranked(twice)] if counted.total else []
    return SpellAdvice(choices, f"from {counted.total:,} games (LoLalytics)") if choices else None


def usual_pair(champion: str, numbers: list[int], games: int, of: int, lane: Lane) -> SpellAdvice | None:
    """Only u.gg's most played pair, if LoLalytics can't be read."""
    table = as_table([[*numbers, 0.0, games]], lane) if len(numbers) == 2 and of else {}
    return SpellAdvice([Choice(p, f"{_percent(games / of)} of {champion} players {TAKE}") for p in table], "from u.gg") if table else None


# ---- skills

@dataclass
class Skills:
    order: str  # "QEW": max Q first, then E, then W. (R whenever you can.)
    start: str  # the first three points, "" if not known
    why: str


@dataclass
class SkillAdvice:
    choices: list[Skills]  # the first one is the suggestion


def _maxed(path: str) -> str:
    """The two skills that get the most of the first ten points: "QE"."""
    basic = sorted(dict.fromkeys(path), key=lambda k: (-path.count(k), path.index(k)))
    return "".join(k for k in basic if k != "R" or path.count("R") > 2)[:2]  # (Udyr's R is a skill like the others)


def _starts(paths: Table, order: str) -> Table:
    out: Table = {}
    for path, (won, games) in paths.items():
        if _maxed(path) == order[:2]:
            before = out.get(path[:3], (0.0, 0))
            out[path[:3]] = (before[0] * before[1] + won * games) / (before[1] + games), before[1] + games
    return out


def advise_skills(champion: str, played: Played, against: dict[str, Played]) -> SkillAdvice | None:
    counted = Counted(champion, played.skills, {n: p.skills for n, p in against.items()})
    if not counted.total:
        return None
    out = []
    for order in counted.ranked():
        starts = Counted(champion, _starts(played.paths, order), {n: _starts(p.paths, order) for n, p in against.items()})
        first = starts.ranked() if starts.total else []
        out.append(Skills(order, first[0] if first else "", counted.why(order, "do that")))
    return SkillAdvice(out) if out else None


def usual_skills(champion: str, order: str, path: list[str]) -> SkillAdvice | None:
    """Only u.gg's most played order, if LoLalytics can't be read."""
    if not re.match(r"^[QWER]{3}$", order):
        return None
    return SkillAdvice([Skills(order, "".join(path[:3]) if len(path) >= 3 else "", f"what most {champion} players do (u.gg)")])


def _percent(share: float) -> str:
    return "under 1%" if share < 0.01 else f"{100 * share:.0f}%"
