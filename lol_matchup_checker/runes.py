"""Rune pages: Riot's rune list, the setups players use on MID.GG, and which page to suggest.

MID.GG has, for ~140 pros and streamers and each champion they play a lot, their most played setup and
an alternative: the six runes and the core items that go with them. Its page for a champion has the
same for everyone together, and lists who plays it a lot.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .data import Lane
from .deeplol import SERVERS
from .live import position_lane
from .pages import clean, read_tokens

MID = "https://mid.gg"
SHARDS = {5001: "Growing health", 5005: "Attack speed", 5007: "Ability haste", 5008: "Adaptive force", 5010: "Move speed",
          5011: "Health", 5013: "Tenacity", 5002: "Armor", 5003: "Magic resist"}


@dataclass(frozen=True)
class Rune:
    id: int
    name: str
    tree: int
    row: int  # 0 = keystones
    icon: str


def _shard(cid: int, picture: str) -> Rune:
    return Rune(cid, SHARDS[cid], 0, 0, f"perk-images/StatMods/StatMods{picture}Icon.png")


_FORCE, _HEALTH = _shard(5008, "AdaptiveForce"), _shard(5001, "HealthScaling")
SHARD_ROWS = [[_FORCE, _shard(5005, "AttackSpeed"), _shard(5007, "CDRScaling")],  # as in League, top to bottom
              [_FORCE, _shard(5010, "MovementSpeed"), _HEALTH],
              [_shard(5011, "HealthPlus"), _shard(5013, "Tenacity"), _HEALTH]]


def full_shards(own: list[int], usual: list[int] = ()) -> list[int]:
    """One shard for each row: the page's own where they fit, else the usual ones, else what nearly everyone takes."""
    out = []
    for n, (row, normal) in enumerate(zip(SHARD_ROWS, (5008, 5008, 5001))):
        fits = {r.id for r in row}
        out.append(next((ids[n] for ids in (own, usual) if len(ids) == 3 and ids[n] in fits), normal))
    return out


class Runes:
    def __init__(self, raw: list):
        self.tree_icons: dict[int, str] = {t["id"]: t.get("icon", "") for t in raw}
        self.trees: dict[int, str] = {t["id"]: t["name"] for t in raw}
        self.rows: dict[int, list[list[Rune]]] = {
            t["id"]: [[Rune(r["id"], clean(r["name"]), t["id"], n, r["icon"]) for r in slot["runes"]] for n, slot in enumerate(t["slots"])]
            for t in raw}
        everything = [r for rows in self.rows.values() for row in rows for r in row]
        self.by_id = {r.id: r for r in everything}
        self.by_name = {r.name.lower(): r for r in everything}

    def named(self, text: str) -> Rune | None:
        return self.by_name.get(text.lower())


@dataclass
class Setup:
    """A rune page with, if known, the core items played with it."""
    runes: list[int]
    items: list[int] = field(default_factory=list)
    games: int = 0
    total: int = 0  # of how many games in all
    win_rate: int | None = None
    shards: list[int] = field(default_factory=list)
    lane: str = ""
    source: str = ""

    @property
    def perks(self) -> tuple[int, ...]:
        """All nine, as League wants them."""
        return (*self.runes, *self.shards)

    @property
    def keystone(self) -> int:
        return self.runes[0] if self.runes else 0


def tidy(ids: list[int], runes: Runes) -> list[int] | None:
    """The six runes in the order of the rune page (main tree, then second tree), or None if it isn't a full page."""
    known = [runes.by_id[i] for i in dict.fromkeys(ids) if i in runes.by_id]
    keystones = [r for r in known if r.row == 0]
    if len(known) != 6 or len(keystones) != 1:
        return None
    main = sorted((r for r in known if r.tree == keystones[0].tree), key=lambda r: r.row)
    second = sorted((r for r in known if r.tree != keystones[0].tree), key=lambda r: r.row)
    if [r.row for r in main] != [0, 1, 2, 3] or len({r.tree for r in second}) != 1 or len({r.row for r in second}) != 2:
        return None
    return [r.id for r in main + second]


# ------------------------------------------------------------------ MID.GG

@dataclass
class MidPage:
    setups: list[Setup]
    players: list[tuple[str, str, int]]  # (name in the address, name, games on this champion): only who plays it a lot


_OF = re.compile(r"([\d,.]+) of ([\d,.]+) games", re.I)
_RANKED = re.compile(r"([\d,.]+) ranked games", re.I)
_WON = re.compile(r"(\d+)% win rate", re.I)
_LANE = re.compile(r"^(top|jungle|mid|middle|bot|bottom|adc|support)( lane)?$", re.I)


def _number(text: str) -> int:
    return int(re.sub(r"\D", "", text) or 0)


def read_mid(page: str, runes: Runes, items) -> MidPage:
    """A streamer's or a champion's MID.GG page. A new setup starts at every keystone; how often it was
    played stands before it."""
    tokens = read_tokens(page)
    setups: list[Setup] = []
    games = total = 0
    won, lane = None, ""
    for t in tokens:
        rune = runes.named(t)
        if rune:
            if rune.row == 0 and (not setups or len(setups[-1].runes) > 1):
                setups.append(Setup([rune.id], games=games, total=total or games, win_rate=won, lane=lane, source="MID.GG"))
                games, total, won = 0, 0, None
            elif setups and rune.id not in setups[-1].runes and len(setups[-1].runes) < 6:
                setups[-1].runes.append(rune.id)
            continue
        cid = int(t[6:]) if t.startswith("#item ") else items.by_name.get(t)
        item = items.bought(cid) if cid else None
        if item:
            if setups and item.id not in setups[-1].items and len(setups[-1].items) < 6:
                setups[-1].items.append(item.id)
            continue
        if m := _OF.search(t):
            games, total = _number(m[1]), _number(m[2])
        elif m := _RANKED.search(t):
            games = total = _number(m[1])
        if m := _WON.search(t):
            won = int(m[1])
        if m := _LANE.match(t):
            found = position_lane(m[1])
            lane = found.value if found else ""
    good = []
    for s in setups:
        order = tidy(s.runes, runes)
        if order and all((s.lane, order) != (g.lane, g.runes) for g in good):
            s.runes = order
            good.append(s)
    return MidPage(good, _players(tokens))


def _name(texts: list[str], slug: str) -> str:
    """A streamer's name among the texts of their link ("Canyon avatar", "SOOP", "Canyon"), "" if it isn't there."""
    for text in texts:
        name = re.split(r"\s+[\d,.]+\s", re.sub(r"\s+avatar$", "", text, flags=re.I))[0]
        if not name.startswith("#") and name.lower().replace(" ", "").startswith(slug.lower()[:4]):
            return name
    return ""


def read_streamers(page: str) -> list[tuple[str, str]]:
    """MID.GG's list of everyone: [(name in the address, name)]."""
    tokens = read_tokens(page)
    found: dict[str, str] = {}
    for n, t in enumerate(tokens):
        if m := re.match(r"^#link (?:https?://(?:www\.)?mid\.gg)?/streamer/([^/?#]+)$", t):
            found.setdefault(m[1], _name(tokens[n + 1:n + 4], m[1]) or m[1])
    return list(found.items())


def read_profiles(page: str) -> list[list[str]]:
    """The accounts linked on a streamer's page: [[server, name, tag]]."""
    from urllib.parse import unquote

    found = []
    for t in read_tokens(page):
        if m := re.match(r"^#link (?:https?://(?:www\.)?mid\.gg)?/lol/profile/([a-z0-9]+)/([^/?#]+)-([^-/?#]+)$", t):
            server = m[1].upper()
            entry = [SERVERS.get(server, server), unquote(m[2]), unquote(m[3])]
            if entry not in found:
                found.append(entry)
    return found


def _players(tokens: list[str]) -> list[tuple[str, str, int]]:
    """(name in the address, name, games on this champion). A streamer has several links: one with the picture,
    one with the name, one with the number. The list has everyone who ever played the champion in a video, even once.
    Who really plays it (about ten games or more) has a page about it, with runes and items: only they count."""
    names: dict[str, str] = {}
    games: dict[str, int] = {}
    own_page: set[str] = set()
    for n, t in enumerate(tokens):
        m = re.match(r"^#link (?:https?://(?:www\.)?mid\.gg)?/streamer/([^/?#]+)(/(?!vod)[^/?#]+)?$", t)
        if not m:
            continue
        slug, texts = m[1], []
        if m[2]:
            own_page.add(slug)
        for text in tokens[n + 1:n + 8]:
            if text.startswith("#link"):
                break
            texts.append(text)
        if name := _name(texts, slug):
            names.setdefault(slug, name)
        count = next((g for text in texts if (g := re.search(r"(?:^|\s)(\d[\d,.]*)\s+(?:\D{1,20}\s)?VODs?\b", text, re.I))), None)
        if count:
            games[slug] = max(games.get(slug, 0), _number(count[1]))
    return sorted(((slug, names.get(slug, slug), n) for slug, n in games.items() if n and slug in own_page), key=lambda p: -p[2])


# ------------------------------------------------------------------ which page to suggest

@dataclass
class Advice:
    """The rune page to take, and other pages that are played."""
    page: Setup
    note: str  # who plays it, how often
    others: list[tuple[Setup, str]]


def advise(lane: Lane, *, player: str = "", player_setups: list[Setup] = (), keystones: Counter | None = None,
           ugg: Setup | None = None, ugg_name: str = "", mid: MidPage | None = None) -> Advice | None:
    """player_setups: the chosen player's own pages. Otherwise the keystone most pros take (`keystones`, from
    ProBuilds), filled in with the full page that goes with it from u.gg or MID.GG."""
    def described(s: Setup) -> str:
        won = f", {s.win_rate}% won" if s.win_rate else ""
        latest = "the latest " if s.source == "latest" else ""
        return f"{s.games:,} of {latest}{s.total:,} games{won}"

    for s in [*player_setups, *(mid.setups if mid else []), *([ugg] if ugg else [])]:
        s.shards = full_shards(s.shards, ugg.shards if ugg else [])  # not every site has them

    if player and player_setups:
        first, *rest = sorted(player_setups, key=lambda s: -s.games)
        return Advice(first, f"{player}: {described(first)}", [(s, described(s)) for s in rest])

    mid_setups = [s for s in (mid.setups if mid else []) if s.lane in ("", lane.value)] or (mid.setups if mid else [])
    pages: dict[int, tuple[Setup, str]] = {}
    for s in mid_setups:
        pages.setdefault(s.keystone, (s, f"MID.GG, {s.games:,} games"))
    if ugg:
        pages[ugg.keystone] = (ugg, f"{ugg_name}, {ugg.games:,} games")
    if not pages:
        return None
    pros = sum(keystones.values()) if keystones else 0

    def share(k: int) -> float:
        return keystones[k] / pros if pros else 0.0

    def text(k: int) -> str:
        page_from = pages[k][1]
        return f"{100 * share(k):.0f}% of pros take this keystone · page from {page_from}" if share(k) else f"from {page_from}"

    order = sorted(pages, key=lambda k: (-share(k), pages[k][0] is not ugg, -pages[k][0].games))
    return Advice(pages[order[0]][0], text(order[0]), [(pages[k][0], text(k)) for k in order[1:] if share(k) >= 0.05 or not pros])
