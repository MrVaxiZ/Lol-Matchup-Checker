"""What to build in this game: what pros build on your champion, adjusted to the two teams.

Where the numbers come from:
- ProBuilds.net: the latest ~45 games pros played on the champion, with every item they ended up with.
- u.gg: the most played build at your rank, and the options for the 4th to 6th item.
- DeepLoL and MID.GG: the latest matches and the usual setups of single players, for "build like ..."
  (see deeplol.py and runes.py).
- Riot's Data Dragon: what each item costs, gives, and is built from.

Only items that pros or many players really build on the champion are suggested. (Two exceptions: if all of a
tank's usual items protect from the wrong kind of damage, another tank item takes their place, and whoever takes
one of the two defensive boots can take the other.) The two teams
(what they play and, during the game, what they've bought), what you already have and how you're doing
decide which of those fit best, and more so for later items: the first is what the champion needs in any
game. A player's or the pros' usual items are a strong vote, but one that does nothing in this game is left
out (see useless). Items go with runes: builds played with another keystone than yours aren't mixed in.
"""

from __future__ import annotations

import re
import threading
import zlib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from urllib.parse import quote

from . import spells
from .data import Lane
from .deeplol import MATCHES_AT_ONCE, PAGES, SERVERS, WANTED_GAMES, Account, DeepLol, People, Person, account
from .ingame import GamePlayer
from .live import LiveData, failed, not_there, reliable_wr
from .pages import clean, read_tokens
from .player import damage, is_support, is_tank
from .runes import MID, Advice, MidPage, Runes, Setup, advise, read_mid, read_profiles, read_streamers, tidy
from .ugg_data import BASE, DDRAGON, EMERALD_PLUS, RANK_LABELS, ROLE_KEYS, WORLD, NotFound, _get_bytes

PROBUILDS = "https://probuilds.net/champions/details/"
LOLALYTICS = "https://lolalytics.com/lol/{}/build/"
LOLALYTICS_VS = "https://lolalytics.com/lol/{}/vs/{}/build/"
RETRY_SECONDS = (3, 10, 30, 120)  # after something failed once, twice, ...
NOT_THERE = 1000  # misses, if there's no such page
PRO_FRESH_HOURS, OVERVIEW_FRESH_HOURS, MID_FRESH_HOURS = 12, 24, 24
DAMAGE_FRESH_HOURS = 14 * 24  # hardly changes from patch to patch
PERSON_FRESH_HOURS, STREAMERS_FRESH_HOURS, NEW_PEOPLE_HOURS = 2, 7 * 24, 20
PEOPLE_FILE = "people.json"
# Who's listed for a champion: the ones who really play it, not everyone who once did
PLAYS_IT = 5  # known games on it
PRO_PLAYS_IT = 3  # ... of the latest ~45 pro games on ProBuilds
FEWEST_GAMES = 3  # with fewer found when their matches are read, there's nothing to go by
ENOUGH_OWN_GAMES = 5  # a player's latest games on a champion to go by them rather than by MID.GG's summary
ENOUGH_SAME_STYLE = 8  # pro games with your keystone to leave out the ones with other keystones
ENOUGH_PRO_GAMES = 15  # with this many, pros count fully (60%, u.gg's players 40%)

# What champions do besides damage. Riot's data doesn't say, and it rarely changes.
HEALERS = frozenset("""Aatrox Belveth Briar DrMundo Fiddlesticks Fiora Gwen Illaoi Kayn Milio Nami Nilah Olaf Renekton
    Samira Senna Seraphine Sona Soraka Swain Sylas Taric Trundle Vladimir Volibear Warwick Yuumi Zac""".split())
SHIELDERS = frozenset("Ivern Janna Karma Lulu Milio Renata Seraphine Sett Shen Sona TahmKench Taric Yuumi".split())
# Riot rates these as half and half, but their abilities do magic damage
MAGIC_ABILITIES = {"Alistar", "Bard", "Blitzcrank", "Braum", "Leona", "Rammus", "Rell", "Taric", "Thresh"}
# Really built both ways, so it's worth saying which one it is this time
FLEXIBLE = frozenset("""Ezreal Kaisa Katarina Kayle KogMaw Shaco Shyvana TwistedFate Twitch Udyr Varus Volibear""".split())
# Passives whose damage Riot's short text doesn't give a type for, or that only sound like they deal some
PASSIVES = {**dict.fromkeys("""Akali Akshan Brand Irelia Kayn Lillia Maokai Mel Milio Mordekaiser Renata Rumble TahmKench Vex""".split(), ("AP",)),
            **dict.fromkeys("Ambessa Briar Caitlyn Jhin KSante Qiyana Riven Senna Shaco Sion Talon XinZhao".split(), ("AD",)),
            "Fiora": ("TD",), "Amumu": ("TD",), "Kassadin": ()}
# Keystones that deal damage of their own. "main" (adaptive damage): whatever the champion deals more of
KEYSTONES = {9923: "TD", 8369: "TD", 8437: "AP", 8439: "AP", 8992: "AP",
             **dict.fromkeys((8112, 8128, 8005, 8008, 8229, 8214), "main")}
DOMINATION = 8100
HIDDEN_TRUE = (8126, 8143)  # Cheap Shot and Sudden Impact: true damage, but the game doesn't show who has them
USUAL_AMOUNT = 15_000  # damage to champions in a game, if it isn't known
CLEAR_WAY_GOLD = 1000  # in attack damage or ability power: a starting item doesn't say anything yet
STUNNERS = frozenset("""Alistar Amumu Annie Ashe Blitzcrank Braum Elise Galio Leona Lissandra Lux Malzahar Maokai Morgana
    Nautilus Neeko Ornn Rakan Rell Sejuani Sion Skarner TahmKench Thresh TwistedFate Veigar Vi Zac Zyra""".split())
# Live off their basic attacks, besides the champions Riot calls marksmen first ...
ATTACKERS = frozenset("""Azir Belveth Briar Fiora Gwen Irelia Jax Kayle MasterYi Nasus Nilah Nocturne Olaf Shyvana Trundle
    Tryndamere Udyr Viego Volibear Warwick XinZhao Yasuo Yone""".split())
CASTERS = frozenset("Corki Ezreal Jhin Smolder".split())  # ... and marksmen whom slower attacks hardly bother


# ------------------------------------------------------------------ items

UNIQUE = ("Spellblade", "Lifeline", "Immolate", "Cleave", "Annul", "Manaflow")  # you can own one item of each
IGNORED = {"Consumable", "Trinket", "Jungle", "Lane"}
SNOWBALL = {"Mejai's Soulstealer", "Hubris"}  # only good if you get kills and don't die
CATCH_UP_ITEMS = 2  # so many of the next items are picked for catching up, the rest as usual


@dataclass(frozen=True)
class Item:
    id: int
    name: str
    total: int
    recipe_cost: int  # what's left to pay when you own all the parts
    parts: tuple[int, ...]
    tags: frozenset[str]
    groups: frozenset[str]  # you can't own two items that share one
    stats: tuple[float, float, float, float, float]  # attack damage, ability power, armor, magic resist, health
    does: frozenset[str]  # see _does
    deals: frozenset[str]  # see _deals
    boots: bool
    finished: bool
    sell: int = 0  # gold you get back
    at_risk: tuple[int, int] = (0, 0)  # stacks lost with every death, and the ability power of each (Mejai's)

    @property
    def tanky(self) -> bool:
        _ad, _ap, armor, mr, health = self.stats
        return health >= 300 and (armor >= 25 or mr >= 25)


def _does(text: str, passives: set[str]) -> set[str]:
    plain = re.sub(r"<[^>]+>", " ", text)
    out = set()
    if re.search(r"\bWounds\b", plain):
        out.add("wounds")
    if re.search(r"\d+%\s+Armor Penetration", plain) or "Carve" in passives:
        out.add("armor_pen")
    if re.search(r"\d+%\s+Magic Penetration", plain) or "Vile Decay" in passives:
        out.add("magic_pen")
    if re.search(r"\d+\s+Lethality", plain):
        out.add("lethality")
    if "Shield Reaver" in passives:
        out.add("cuts_shields")
    if re.search(r"less damage from Critical", plain, re.I):
        out.add("stops_crits")
    if re.search(r"\d+%\s+Tenacity", plain):
        out.add("tenacity")
    if re.search(r"Reduce the\s+Attack Speed", plain):
        out.add("slows_attacks")
    if re.search(r"incoming damage from\s+Attacks|struck by an\s+Attack", plain):
        out.add("blocks_attacks")
    if "wounds" in out and re.search(r"struck by an\s+Attack", plain):
        out.add("thorns")  # only cuts the healing of those who attack you
    if passives & {"Quicksilver", "Purify"}:
        out.add("ends_stuns")
    if "Lifeline" in passives and re.search(r"Taking\s+magic damage", plain):
        out.add("only_magic")  # Maw's shield
    if passives & {"Sacrifice", "Unmake"}:
        out.add("helps_team")  # Knight's Vow, Abyssal Mask
    if passives & {"Rebirth", "Time Stop"}:
        out.add("saves_you")
    if passives & {"Giant Slayer", "Mist's Edge", "Torment"}:  # Dominik's, Ruined King, Liandry's
        out.add("beats_health")
    return out


def _at_risk(text: str) -> tuple[int, int]:
    plain = " ".join(re.sub(r"<[^>]+>", " ", text).split())
    lost, each = re.search(r"(\d+) Glory is lost on death", plain), re.search(r"Gain (\d+) Ability Power per Glory", plain)
    return (int(lost[1]), int(each[1])) if lost and each else (0, 0)


def _deals(text: str) -> frozenset[str]:
    """Which kinds of damage an item itself deals to champions. Not "Dealing magic damage slows ...": that only says when."""
    plain, out = " ".join(re.sub(r"<(?!/?(?:physical|magic|true)Damage)[^>]*>", " ", text).split()), set()
    for m in re.finditer(r"<(physical|magic|true)Damage>.*?</\1Damage>", plain):
        before, after = plain[:m.start()], plain[m.end():]
        if (re.search(r"\b(?:deals?|Deal|dealing|applies|for|as)(?: an?(?: additional)?)? ?$", before) or re.match(r" On-Hit", after)) and not (
                re.match(r" (?:to|against) (?:minions|monsters)", after) or re.search(r"Their next Attack[^.]*$", before)):
            out.add(_KINDS[m[1]])
    if re.search(r"dealing +magic damage", plain):  # Hextech Gunblade isn't marked
        out.add("AP")
    return frozenset(out)


_KINDS = {"physical": "AD", "magic": "AP", "true": "TD"}


class Items:
    """Riot's item list, Summoner's Rift only."""

    def __init__(self, raw: dict):
        self.by_id: dict[int, Item] = {}
        self.same: dict[int, int] = {}  # upgraded forms (Muramana, tier 3 boots) -> the item you buy
        data = raw["data"]
        rift = {k: v for k, v in data.items() if v.get("maps", {}).get("11") and int(k) < 10_000}

        def is_boots(v: dict) -> bool:  # Riot forgot the tag on one of the upgraded boots
            parts = v.get("from") or ()
            return "Boots" in v.get("tags", ()) or len(parts) == 1 and "Boots" in rift.get(parts[0], {}).get("tags", ())

        for key, v in rift.items():
            cid, gold, tags = int(key), v.get("gold", {}), frozenset(v.get("tags") or ())
            parts = tuple(int(p) for p in v.get("from") or ())
            if v.get("specialRecipe"):
                self.same[cid] = int(v["specialRecipe"])
            elif is_boots(v) and v.get("depth", 1) >= 3 and parts:
                self.same[cid] = parts[0]
            text = v.get("description") or ""
            passives = set(re.findall(r"<(?:passive|active)>([^<]+)<", text))
            does = _does(text, passives)
            s = v.get("stats") or {}
            boots = is_boots(v)
            grown = [p for p in v.get("into") or () if p in rift and not is_boots(rift[p])]
            finished = (gold.get("purchasable", False) and not grown and not tags & IGNORED and cid not in self.same
                        and (bool(parts) if boots else gold.get("total", 0) >= 1900))
            groups = {p for p in UNIQUE if p in passives}
            groups |= {"boots"} if boots else set()
            groups |= {"last whisper"} if "armor_pen" in does else set()
            groups |= {"void"} if "magic_pen" in does else set()
            self.by_id[cid] = Item(
                cid, clean(v["name"]), int(gold.get("total", 0)), int(gold.get("base", 0)), parts, tags, frozenset(groups),
                tuple(float(s.get(k, 0)) for k in ("FlatPhysicalDamageMod", "FlatMagicDamageMod", "FlatArmorMod",
                                                   "FlatSpellBlockMod", "FlatHPPoolMod")),
                frozenset(does), frozenset() if "Consumable" in tags else _deals(text.split("</stats>")[-1]), boots, finished,
                int(gold.get("sell", 0)), _at_risk(text))
        self.by_name = {}
        for i in self.by_id.values():  # a name can be there twice; the buyable one counts
            if i.name not in self.by_name or i.finished:
                self.by_name[i.name] = i.id

    def bought(self, cid: int) -> Item | None:
        """The item as you buy it: Muramana -> Manamune, Armored Advance -> Plated Steelcaps."""
        return self.by_id.get(self.same.get(cid, cid))

    def finished(self, ids) -> list[Item]:
        found = [self.bought(i) for i in ids]
        return [i for i in dict.fromkeys(found) if i and i.finished]

    def cost(self, cid: int, owned: list[int]) -> int:
        """Gold still needed for the item. Uses up the parts found in `owned`."""
        if cid in owned:
            owned.remove(cid)
            return 0
        item = self.by_id.get(cid)
        if not item:
            return 0
        return item.recipe_cost + sum(self.cost(p, owned) for p in item.parts)

    def worth(self, ids) -> int:
        return sum(i.total for c in ids if (i := self.by_id.get(c)))

    def buy_now(self, cid: int, gold: int, owned: list[int], first: Callable[[Item], bool] = lambda i: False) -> list[int]:
        """The biggest steps towards the item that `gold` pays for. Parts that are `first` come before bigger ones."""
        price = self.cost(cid, list(owned))
        if price == 0:
            self.cost(cid, owned)
            return []
        if price <= gold:
            self.cost(cid, owned)
            return [cid]
        out, item = [], self.by_id[cid]
        for part in sorted(item.parts, key=lambda p: (not (p in self.by_id and first(self.by_id[p])), -self.cost(p, list(owned)))):
            before = list(owned)
            got = self.buy_now(part, gold, owned, first)
            gold -= sum(self.cost(g, list(before)) for g in got)
            out += got
        return out


# ------------------------------------------------------------------ ProBuilds.net

@dataclass
class ProGame:
    versus: int  # the opponent's champion id, 0 if unknown
    items: list[int]
    player: str = ""
    keystone: int = 0
    runes: list[int] = field(default_factory=list)  # only known for a single player's own games
    shards: list[int] = field(default_factory=list)
    won: bool = False
    match: str = ""  # "EUW1_8092134999": to look it up on DeepLoL

    def by(self, key: str, name: str) -> bool:
        """Is it the chosen player's? (The sites don't write every name alike: FEBIVEN, Febiven.)"""
        return bool(self.player) and self.player.lower() in (name.lower(), key[4:].lower() if key.startswith("pro:") else "")


_MATCH = re.compile(r"^#link .*[?&]m=([A-Z]+\d?_\d+)(?:&|$)")
_AGO = re.compile(r"^(?:an?|\d+)\s*[a-z]+\.?\s+ago$|^just now$", re.I)
_SERVER = re.compile(r"^[A-Z]{2,4}\d?$")
_CHAMPION = re.compile(r"^(\d+) League of Legends Champion$", re.I)


def read_probuilds(page: str, items: Items, runes: Runes | None = None) -> list[ProGame]:
    """The games on a champion's ProBuilds page. Every game starts with how long ago it was."""
    tokens = read_tokens(page)
    timed = any(_AGO.match(t) for t in tokens)
    starts_with = _AGO if timed else re.compile(r"^vs\.?$", re.I)  # else the "vs" between the two champions
    games: list[ProGame] = []
    champions: list[int] = []
    server = False
    match = ""  # the link to a game stands before it
    for t in tokens:
        if m := _MATCH.match(t):
            match = m[1]
            continue
        if starts_with.match(t):
            games.append(ProGame(0, [], match=match))
            match = ""
            champions, server = [], False
            continue
        if not games:
            continue
        game = games[-1]
        if m := _CHAMPION.match(t):
            champions.append(int(m[1]))
            others = [c for c in champions if c != champions[0]] if timed else champions
            game.versus = others[0] if others else 0
            continue
        if timed and not champions:  # time, length, server, player
            if server and not game.player and not t.startswith("#"):
                game.player = t
            server = server or bool(_SERVER.match(t))
            continue
        rune = runes.named(t) if runes and not game.keystone else None
        if rune and rune.row == 0:
            game.keystone = rune.id
            continue
        cid = int(t[6:]) if t.startswith("#item ") else items.by_name.get(t)
        if cid in items.by_id and cid not in game.items:
            game.items.append(cid)
    return [g for g in games if g.items]


# ------------------------------------------------------------------ u.gg's most played build

@dataclass
class Overview:
    start: list[int]
    core: list[int]
    core_games: int
    late: list[list[tuple[int, int, int]]]  # 4th, 5th, 6th item: (item, wins, games)
    games: int
    rank: str = EMERALD_PLUS  # whose games these are
    runes: list[int] = field(default_factory=list)  # as they come, see tidy
    rune_games: int = 0
    shards: list[int] = field(default_factory=list)
    spells: list[int] = field(default_factory=list)  # summoner spells, by number
    spell_games: int = 0
    skills: str = ""  # "QEW": which one is maxed first
    path: list[str] = field(default_factory=list)  # every single point


def read_overview(raw, lane: Lane, rank: str) -> Overview | None:
    """u.gg's build file. Tries your rank first, then bigger groups if hardly anyone plays the champion there."""
    ranks = raw.get(WORLD) if isinstance(raw, dict) else None
    best = None
    for r in dict.fromkeys((rank, EMERALD_PLUS, "8")):
        try:
            d = ranks[r][ROLE_KEYS[lane]][0]
            found = Overview([int(i) for i in d[2][2]], [int(i) for i in d[3][2]], int(d[3][0]),
                             [[(int(o[0]), int(o[1]), int(o[2])) for o in slot] for slot in d[5][:3]], int(d[6][1]), r,
                             [int(i) for i in d[0][4]], int(d[0][0]))
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        try:
            found.shards = [int(i) for i in d[8][2]]
        except (IndexError, TypeError, ValueError):
            pass
        try:
            found.spells, found.spell_games = [int(i) for i in d[1][2]], int(d[1][0])
        except (IndexError, TypeError, ValueError):
            pass
        try:
            found.skills, found.path = str(d[4][3]), [str(k) for k in d[4][2]]
        except (IndexError, TypeError, ValueError):
            pass
        if found.games >= 300:
            return found
        if best is None or found.games > best.games:
            best = found
    return best


# ------------------------------------------------------------------ the two teams

@dataclass
class Fighter:
    champ: dict  # {"id", "name", "key", "tags", "attack", "magic"}
    items: list[int] = field(default_factory=list)
    lane: Lane | None = None
    spells: tuple[str, ...] = ()  # summoner spells, () if not known yet
    keystone: int = 0
    trees: tuple[int, ...] = ()
    known_as: tuple[str, str] = ("", "")  # (name, "Pro"/"Streamer") if DeepLoL knows the player


@dataclass
class Behind:
    """Your lane opponent is clearly ahead of you."""
    champ: dict
    items: list[int]
    gold: int  # about how much more they have, in hundreds
    levels: int  # how many levels they're above you


def is_behind(me: GamePlayer, foe: GamePlayer, my_gold: int, items: Items, was: bool = False) -> tuple[int, int] | None:
    """(gold, levels) you're behind the lane opponent, or None if it's close or you're ahead.

    What they own is certain, what they haven't spent yet isn't shown. So it goes by minions, kills and
    assists, but never below what the items prove, nor more than 1,500 unspent gold above it.
    was: you were behind a moment ago. Then it takes a real comeback to end it, so the build doesn't flicker."""
    def boots(p: GamePlayer) -> set[int]:
        return {i for i in p.items if i in items.by_id and items.by_id[i].boots}
    hidden = set() if me.lane != Lane.ADC or boots(me) and boots(foe) else boots(me) | boots(foe)  # see ingame.QuestBoots
    theirs = items.worth(i for i in foe.items if i not in hidden)
    proven = theirs - items.worth(i for i in me.items if i not in hidden) - my_gold
    gold = min(max(foe.earned - me.earned, proven), proven + 1500)
    levels = foe.level - me.level
    enough = max(700, 0.1 * theirs) * (0.5 if was else 1)
    if gold >= enough or (levels >= 2 and gold >= (0 if was else 300)):
        return max(0, round(gold / 100) * 100), max(0, levels)
    return None


@dataclass(frozen=True)
class Mix:
    """What someone's damage consists of, 0-1 each: physical (AD), magic (AP) and true damage (TD)."""
    ad: float
    ap: float
    td: float = 0.0
    source: str = "guess"  # "games": measured in real games, "items": worked out from what they build, "guess"
    amount: float = 0.0  # damage to champions in an average game
    maybe: bool = False  # there may be true damage from runes the game doesn't show

    @property
    def physical(self) -> float:
        """Share of what armor and magic resist can do something about."""
        return self.ad / (self.ad + self.ap) if self.ad + self.ap else 0.5

    def percent(self) -> dict[str, int]:
        """{"AD": 78, "TD": 22}: whole numbers that add up to 100, without the ones that hardly matter."""
        parts = {k: v for k, v in (("AD", self.ad), ("AP", self.ap), ("TD", self.td)) if v >= 0.02}
        whole, step = sum(parts.values()), 1 if self.source == "games" else 5
        out = {k: step * round(100 * v / whole / step) for k, v in parts.items()}
        out[max(out, key=out.get)] += 100 - sum(out.values())
        return {k: v for k, v in out.items() if v}


@dataclass
class Situation:
    me: Fighter
    lane: Lane
    allies: list[Fighter]  # without you
    enemies: list[Fighter]
    gold: int | None = None  # None: the game hasn't started yet
    seconds: float = 0.0
    keystone: int = 0  # the one you're playing, 0 if not known yet
    behind: Behind | None = None
    my_runes: tuple[int, ...] = ()  # all of them, () if not known
    shown: tuple[float, dict[str, Mix]] | None = None  # Teams.physical and .mixes a moment ago
    dealt: dict[int, Mix] = field(default_factory=dict)  # champion -> what its damage usually consists of (LoLalytics)
    abilities: dict[int, list[Ability]] = field(default_factory=dict)
    streak: int = 0  # your kills since you last died
    quest_done: bool = False  # bot lane: your boots have a slot of their own. Maybe it's not known which ones they are
    normal_boots: bool = False  # you have boots (of any kind) in a normal slot
    full: bool = False  # there's something in each of your six item slots


@dataclass
class Teams:
    """What matters for your build, read from both teams."""
    physical: float  # share of their damage, without true damage, that armor helps against; whoever is ahead counts more
    armored: list[str]  # enemies who are hard to kill with attack damage
    resistant: list[str]  # ... with magic damage
    healthy: list[str]
    squishy: list[str]
    healers: list[str]
    shielders: list[str]
    crit: list[str]
    stunners: list[str]
    we_have_tank: bool
    we_have_wounds: str  # the teammate who already cuts healing
    we_lack: str  # "magic", "physical" or ""
    mixes: dict[str, Mix] = field(default_factory=dict)  # enemy -> what their damage consists of
    sources: dict[str, dict[str, list[Source]]] = field(default_factory=dict)  # enemy -> "AP" -> what deals it, in this game
    def mostly(self) -> tuple[str, int]:
        """("AP", 4) if nearly all of them deal mostly that, else ("", 0)."""
        ap, ad = (sum(m.physical <= 0.4 for m in self.mixes.values()), sum(m.physical >= 0.6 for m in self.mixes.values()))
        if max(ap, ad) < 4:
            return "", 0
        if ap > ad and self.physical <= 0.5:
            return "AP", ap
        return ("AD", ad) if ad > ap and self.physical >= 0.5 else ("", 0)

    going: dict[str, str] = field(default_factory=dict)  # enemy -> "AD", "AP" or "hybrid", if that's worth saying
    total: Mix = Mix(0.5, 0.5)  # their damage, all together
    attackers: list[str] = field(default_factory=list)  # enemies who live off their basic attacks


@dataclass(frozen=True)
class Ability:
    key: str  # "Passive", "Q", "W", "E" or "R"
    name: str
    picture: str  # "spell/Deceive.png"
    deals: tuple[str, ...]  # "AD", "AP", "TD"


_MARKED = re.compile(r"<(physical|magic|true)Damage>(.*?)</\1Damage>", re.S)


def read_abilities(champ: dict) -> list[Ability]:
    """A champion's own file from Data Dragon -> which kinds of damage each ability deals.
    The texts of Q to R mark every damage number with its kind; a passive's is only plain words."""
    text = re.sub(r"<[^>]*>", "", champ["passive"]["description"])
    kinds = PASSIVES.get(champ["id"], tuple(_KINDS[k.lower()] for k in re.findall(r"(physical|magic|true) damage", text, re.I)))
    out = [Ability("Passive", clean(champ["passive"]["name"]), "passive/" + champ["passive"]["image"]["full"], tuple(dict.fromkeys(kinds)))]
    for key, spell in zip("QWER", champ["spells"]):
        found = [_KINDS[kind] for kind, inside in _MARKED.findall(spell["tooltip"])
                 if not re.search(r"(?<!Magic )Attack Damage|Ability Power|Mana\b|monster|minion", inside)]  # that's gained, or not for you
        out.append(Ability(key, clean(spell["name"]), "spell/" + spell["image"]["full"], tuple(dict.fromkeys(found))))
    return out


def ability_name(a: Ability) -> str:
    """What its picture is called in the icon store."""
    return "ability " + re.sub(r"\W", "", a.picture.removesuffix(".png"))


_DEALT = re.compile(r"(Physical|Magic|True) Damage(?:[\s:]|<[^>]*>)*(\d[\d,.]*)")


def read_damage(page: str) -> Mix:
    """A champion's LoLalytics page -> what its damage consists of, on average."""
    found: dict[str, int] = {}
    for kind, number in _DEALT.findall(page):
        found.setdefault(kind, int(re.sub(r"\D", "", number)))
    total = sum(found.values())
    if len(found) != 3 or total < 1000:
        raise ValueError("no damage numbers found on the page")
    return Mix(found["Physical"] / total, found["Magic"] / total, found["True"] / total, "games", total)


def _usual(champ: dict) -> float:
    """Which part of a champion's damage is usually physical, 0-1."""
    return 0.2 if champ["name"] in MAGIC_ABILITIES else {"physical": 0.9, "magic": 0.1}.get(damage(champ), 0.5)


def bought_way(ids: list[int], items: Items) -> str:
    """"AD", "AP" or "hybrid", from the gold in attack damage and ability power; "" if it isn't clear yet.
    Parts count too, so a Kai'Sa's first big rod tells already. Items with both don't say anything."""
    ad = ap = 0
    for cid in ids:
        item = items.bought(cid)
        if item and bool(item.stats[0]) != bool(item.stats[1]):
            ad, ap = ad + bool(item.stats[0]) * item.total, ap + bool(item.stats[1]) * item.total
    if ad + ap < CLEAR_WAY_GOLD:
        return ""
    return "AD" if ap <= 0.3 * (ad + ap) else "AP" if ad <= 0.3 * (ad + ap) else "hybrid"


def damage_mix(champ: dict, ids: list[int], items: Items, dealt: dict[int, Mix]) -> tuple[Mix, str]:
    """What a champion's damage consists of in this game, and which way they go if that's worth saying ("" if not).

    What it usually is, unless they build something else. It only changes when their way does, not with every item."""
    usual = _usual(champ)
    base = dealt.get(champ["key"]) or Mix(usual, 1 - usual)
    p, way = base.physical, bought_way(ids, items)
    side = "AD" if p >= 0.65 else "AP" if p <= 0.35 else ""
    if not way or way == side or not side and champ["id"] not in FLEXIBLE:
        return base, ""
    p = {"AD": max(0.67, (1 + p) / 2), "AP": min(0.33, 0.35 * p), "hybrid": 0.35 + 0.3 * p}[way]  # AP still attacks, AD still has the same abilities
    return Mix((1 - base.td) * p, (1 - base.td) * (1 - p), base.td, "items" if base.source == "games" else "guess", base.amount), way


@dataclass(frozen=True)
class Source:
    """Something an enemy has in this game that deals damage."""
    what: str  # "ability", "spell", "rune" or "item"
    of: object  # the Ability, the spell's id, the rune's number or the Item


def damage_sources(f: Fighter, way: str, physical: float, items: Items, abilities: list[Ability]) -> dict[str, list[Source]]:
    """What deals which kind of damage. Only what's certain: what the champion can do, and what the game shows they have.
    Basic attacks aren't in it."""
    out: dict[str, list[Source]] = {"AD": [], "AP": [], "TD": []}
    for a in abilities:
        for kind in a.deals:
            out[kind].append(Source("ability", a))
    for spell in f.spells:
        if spell in ("SummonerDot", "SummonerSmite+"):  # Smite only works on champions once it's upgraded
            out["TD"].append(Source("spell", spell))
    kind = KEYSTONES.get(f.keystone, "")
    if kind == "main":
        kind = way if way in out else "" if way else "AD" if physical >= 0.65 else "AP" if physical <= 0.35 else ""
    if kind:
        out[kind].append(Source("rune", f.keystone))
    for cid in dict.fromkeys(f.items):
        item = items.by_id.get(cid)
        for kind in sorted(item.deals) if item else ():
            out[kind].append(Source("item", item))
    return out


def checked(mix: Mix, sources: dict[str, list[Source]], trees: tuple[int, ...]) -> Mix:
    """The averages without what this enemy doesn't have: many Aatrox take Ignite, but maybe not this one."""
    ap, td = mix.ap if sources["AP"] else 0.0, mix.td if sources["TD"] else 0.0
    left = mix.ad + ap + td
    if not left:
        return mix
    return Mix(mix.ad / left, ap / left, td / left, mix.source, mix.amount * left, not td and mix.td >= 0.02 and DOMINATION in trees)


def _way(physical: float) -> str:
    return "physical" if physical >= 0.65 else "magic" if physical <= 0.35 else "mixed"


def labels(fighters: list[Fighter]) -> list[str]:
    """Their names. With the role if a champion is there twice, which not every kind of game forbids: "Kayle (Mid)"."""
    count, out = Counter(f.champ["name"] for f in fighters), []
    for n, f in enumerate(fighters, start=1):
        name = f.champ["name"]
        if count[name] > 1:
            role = ("ADC" if f.lane == Lane.ADC else f.lane.value.title()) if f.lane else str(n)
            name = f"{name} ({role})" if f"{name} ({role})" not in out else f"{name} ({n})"
        out.append(name)
    return out


def champion_of(label: str) -> str:
    return label.partition(" (")[0]


def _together(mixes: list[Mix]) -> Mix:
    """Everyone's average damage added up."""
    if any(m.source == "guess" or not m.amount for m in mixes):
        n = len(mixes)
        return Mix(sum(m.ad for m in mixes) / n, sum(m.ap for m in mixes) / n, sum(m.td for m in mixes) / n)
    amount = sum(m.amount for m in mixes)
    return Mix(*(sum(getattr(m, k) * m.amount for m in mixes) / amount for k in ("ad", "ap", "td")),
               "games" if all(m.source == "games" for m in mixes) else "items", amount)


def read_teams(s: Situation, items: Items) -> Teams:
    worth = [items.worth(f.items) for f in s.enemies]
    average = sum(worth) / len(worth) if worth else 0
    phys = total = 0.0
    t = Teams(0.5, [], [], [], [], [], [], [], [], is_tank(s.me.champ), "", "")
    for f, name, gold in zip(s.enemies, labels(s.enemies), worth):
        cid, owned = f.champ["id"], [i for c in f.items if (i := items.by_id.get(c))]
        done = items.finished(f.items)
        mix, way = damage_mix(f.champ, f.items, items, s.dealt)
        if way:
            t.going[name] = way
        abilities = s.abilities.get(f.champ["key"])
        if abilities:
            t.sources[name] = damage_sources(f, way, mix.physical, items, abilities)
            mix = checked(mix, t.sources[name], f.trees)
        else:  # can't be checked yet
            mix = replace(mix, source="guess")
        t.mixes[name] = mix
        # whoever is ahead counts more, but only bit by bit: one purchase mustn't turn it around
        weight = (4000 + gold) / (4000 + average) * (mix.amount or USUAL_AMOUNT * (0.5 if is_support(f.champ) else 1.0))
        if not mix.amount and f.champ["tags"][:1] == ["Tank"] and not any(i.stats[0] or i.stats[1] for i in done):
            weight *= 0.6
        phys += weight * mix.physical
        total += weight
        armor, mr, health = (sum(i.stats[n] for i in owned) for n in (2, 3, 4))
        born_tank = f.champ["tags"][:1] == ["Tank"]
        early = gold < 2500 and born_tank  # hasn't bought much yet, but will
        if early or armor >= (30 if born_tank else 60):
            t.armored.append(name)
        if early or mr >= (30 if born_tank else 60):
            t.resistant.append(name)
        if early or health >= (300 if born_tank else 900):
            t.healthy.append(name)
        if not is_tank(f.champ) and armor < 40 and health < 700:
            t.squishy.append(name)
        if cid in HEALERS or any(i.tags & {"LifeSteal", "SpellVamp"} for i in done):
            t.healers.append(name)
        if cid in SHIELDERS:
            t.shielders.append(name)
        if any("CriticalStrike" in i.tags for i in done):
            t.crit.append(name)
        if cid in STUNNERS:
            t.stunners.append(name)
        if cid in ATTACKERS or f.champ["tags"][:1] == ["Marksman"] and cid not in CASTERS or any("AttackSpeed" in i.tags for i in done):
            t.attackers.append(name)
    if total:
        t.physical = phys / total
        # it moves when someone changes what they build. That someone is a bit further ahead is no reason
        if s.shown and s.shown[1] == t.mixes and abs(t.physical - s.shown[0]) < 0.15:
            t.physical = s.shown[0]
        t.total = _together(list(t.mixes.values()))
    team = s.allies + [s.me]
    t.we_have_tank = any(is_tank(f.champ) or sum(i.tanky for i in items.finished(f.items)) >= 2 for f in s.allies)
    for f in s.allies:
        if any("wounds" in i.does for c in f.items if (i := items.by_id.get(c))):
            t.we_have_wounds = f.champ["name"]
    kinds = Counter("unknown" if damage(f.champ) == "unknown" else _way(damage_mix(f.champ, f.items, items, s.dealt)[0].physical)
                    for f in team if not is_support(f.champ))
    if len(team) >= 4 and not kinds["mixed"] and not kinds["unknown"]:
        t.we_lack = "magic" if not kinds["magic"] else "physical" if not kinds["physical"] else ""
    return t


def _names(names: list[str]) -> str:
    if len(names) > 3:
        return f"{names[0]}, {names[1]} and {len(names) - 2} more"
    return ", ".join(names[:-1]) + (" and " if len(names) > 1 else "") + names[-1]


USUAL_ARMOR, USUAL_MR = 90, 50  # what champions have by themselves around the middle of a game
SECOND_LIFE = 1.5  # how much more than armor or health an item helps that saves you from dying
OWN_COUNTS = 0.6  # of what your items give: later in a game, enemies have more damage and penetration


def _taken(physical: float, armor: float, mr: float) -> float:
    """Which part of the enemies' damage gets through, by the game's own formula."""
    return physical * 100 / (100 + USUAL_ARMOR + armor) + (1 - physical) * 100 / (100 + USUAL_MR + mr)


def _protection(physical: float, armor: float, mr: float, have: tuple[float, float] = (0.0, 0.0)) -> float:
    """What an item's armor or magic resist is worth in this game: -0.75 to 0.75. 0 is what it's worth against
    evenly mixed damage if you have none yet. have: armor and magic resist from your other items."""
    def less(p: float, a: float, m: float) -> float:
        return 1 - _taken(p, a + armor, m + mr) / _taken(p, a, m)
    have = have[0] * OWN_COUNTS, have[1] * OWN_COUNTS
    return max(-0.75, min(0.75, 1.4 * (less(physical, *have) / less(0.5, 0, 0) - 1)))


def useless(item: Item, t: Teams) -> str:
    """Why an item does next to nothing for you in this game, whoever builds it: "4 of 5 enemies deal mostly AP".
    "" if it does something. Items that also give damage always do."""
    ad, ap, armor, mr, _health = item.stats
    if item.boots or ad or ap or min(armor, mr) >= 20 or max(armor, mr) < 40 or "helps_team" in item.does:
        return ""
    kind, many = t.mostly()
    wrong, share = ("AP", 1 - t.physical) if armor > mr else ("AD", t.physical)
    if kind == wrong:
        return f"{many} of {len(t.mixes)} enemies deal mostly {kind}"
    return f"most of their damage is {wrong}" if share >= 0.65 else ""


@dataclass(frozen=True)
class Ahead:
    """You're worth a lot to them, so don't die."""
    worth: float  # how much staying alive counts, 0-1
    why: str


def far_ahead(s: Situation, items: Items, was: bool = False) -> bool:
    """Are your items worth clearly more than those of any enemy? was: they were a moment ago. Then it takes more than one
    purchase of theirs to end it."""
    mine, best = items.worth(s.me.items), max((items.worth(f.items) for f in s.enemies), default=0)
    return mine >= 5000 and (mine >= 1.1 * best and mine - best >= 700 if was else mine >= 1.25 * best and mine - best >= 1500)


def is_ahead(s: Situation, items: Items) -> Ahead | None:
    """From what's certain: your kills since you last died, and what everyone's items are worth.
    (The game doesn't tell what the bounty on you is.)"""
    far = far_ahead(s, items)
    if s.streak >= 3:
        return Ahead(min(0.8, 0.35 + 0.08 * (s.streak - 3) + 0.1 * far), f"{s.streak} kills without dying: stay alive")
    return Ahead(0.35, "you're far ahead: stay alive") if far else None


def fits(item: Item, t: Teams, have: tuple[float, float] = (0.0, 0.0), ahead: Ahead | None = None) -> list[tuple[float, str]]:
    """How well an item fits this game: [(bonus, why)]. Bonuses are about -0.75 to 0.9; below 0 it's why it doesn't fit.
    have: armor and magic resist from the items you have before it."""
    out: list[tuple[float, str]] = []
    ad, ap, armor, mr, _health = item.stats
    phys, magic = t.physical, 1 - t.physical
    kind, many = t.mostly()
    if armor >= 20 and mr >= 20:
        out.append((0.1, ""))
    elif armor >= 20 or mr >= 20:
        worth = _protection(phys, armor, mr, have)
        share, name, stat = (phys, "physical", "armor") if armor >= 20 else (magic, "magic", "magic resist")
        against = kind == ("AD" if armor >= 20 else "AP")
        if worth < 0:
            wrong = "AP" if armor >= 20 else "AD"
            why = (f"{many} of {len(t.mixes)} enemies deal mostly {wrong}" if kind == wrong else
                   f"most of their damage is {wrong}" if share <= 0.4 else f"you already have enough {stat}")
            out.append((worth * (0.4 if ad or ap else 1), why))  # its damage is worth the same in every game
        else:
            out.append((worth, f"good against {name} damage" if share >= 0.6 or against else
                        f"your build has no {stat} yet" if not have[armor < 20] and sum(have) >= 40 else ""))
    if "slows_attacks" in item.does or "blocks_attacks" in item.does:
        n, slows = len(t.attackers), "slows_attacks" in item.does
        if n >= 2:
            out.append(((0.15 if slows else 0.08) * n, f"{'slows' if slows else 'weakens'} the attacks of {_names(t.attackers)}"))
        elif not n:
            out.append((-0.4 if slows else -0.2, "none of them relies on basic attacks"))
    if ahead:
        safe = SECOND_LIFE if "saves_you" in item.does else 0.5 * protects(item, phys) if armor or mr or "Lifeline" in item.groups else 0
        if safe >= 0.3:
            out.append((ahead.worth * safe, ahead.why))
    if "wounds" in item.does:
        healers = t.healers
        if "thorns" in item.does:  # mages and enchanters heal without ever hitting you
            healers = [h for h in healers if h in t.attackers or h in t.mixes and t.mixes[h].physical >= 0.5]
        if not healers:
            out.append((-0.6, "it wouldn't cut anyone's healing" if t.healers else "none of them heals much"))
        elif t.we_have_wounds:
            out.append((0.1 * len(healers), ""))
        else:
            out.append((min(0.9, 0.4 + 0.2 * len(healers)), f"cuts the healing of {_names(healers)}"))
    for kind, who, word, lack in (("armor_pen", t.armored, "armor", "magic"), ("magic_pen", t.resistant, "magic resist", "physical")):
        if kind in item.does:
            if who:
                out.append((min(0.8, 0.15 + 0.2 * len(who)), f"cuts through the {word} of {_names(who)}"))
            elif len(t.squishy) >= 4:
                out.append((-0.35, f"hardly any of them has {word}"))
            if t.we_lack == lack:
                out.append((0.25, f"your team has hardly any {lack} damage, so they'll buy {word}"))
    if "lethality" in item.does:
        if len(t.squishy) >= 4:
            out.append((0.3, f"{len(t.squishy)} of them are squishy"))
        elif len(t.armored) >= 2:
            out.append((-0.35, f"{_names(t.armored)} have too much armor for it"))
    if "cuts_shields" in item.does:
        out.append((0.25 + 0.2 * len(t.shielders), f"breaks the shields of {_names(t.shielders)}") if t.shielders else (-0.6, "none of them shields much"))
    if "stops_crits" in item.does:
        if t.crit:
            out.append((0.4, f"{_names(t.crit)} {'builds' if len(t.crit) == 1 else 'build'} crit"))
        elif not t.attackers:
            out.append((-0.25, "none of them builds crit"))
    if "tenacity" in item.does and t.stunners:
        n = len(t.stunners)
        out.append((0.15 * n, f"shortens the stuns of {_names(t.stunners)}" if n >= 2 else ""))
    if "ends_stuns" in item.does:
        n = len(t.stunners)
        out.append((0.15 * n, f"ends the stuns of {_names(t.stunners)}") if n else (-0.4, "hardly any of them can stun"))
    if "only_magic" in item.does and phys >= 0.6:
        out.append((-0.3, "its shield only stops magic damage"))
    if "beats_health" in item.does and len(t.healthy) >= 2:
        out.append((0.3, f"hurts {_names(t.healthy)}, who have a lot of health"))
    if item.tanky and not t.we_have_tank:
        out.append((0.25, "your team has no other tank"))
    return out


def stand_ins(items: Items, t: Teams) -> list[Item]:
    """Tank items every tank can use, against the kind of damage these enemies deal."""
    return [i for i in items.by_id.values() if i.finished and i.tanky and not i.boots and not i.stats[0] and not i.stats[1]
            and max(i.stats[2:4]) >= 40 and "helps_team" not in i.does and "thorns" not in i.does and not useless(i, t)]


def protects(item: Item, physical: float) -> float:
    """How much an item helps against one opponent with this share of physical damage, 0-1."""
    _ad, _ap, armor, mr, health = item.stats
    return min(1.0, min(1.0, armor / 40) * physical + min(1.0, mr / 40) * (1 - physical)
               + 0.4 * min(1.0, health / 400) + (0.3 if "Lifeline" in item.groups else 0))


def catches_up(item: Item, b: Behind, physical: float) -> list[tuple[float, str]]:
    """What helps when the lane opponent is ahead, like fits(): not dying to them, and being done soon."""
    safe = protects(item, physical)
    says_so = safe >= 0.4 and (item.stats[2] or item.stats[3] or "Lifeline" in item.groups)  # health alone isn't it
    out = [(0.7 * safe, f"protects you from {b.champ['name']}" if says_so else "")]
    if not item.boots:
        cheap = (3000 - item.total) / 1000
        out.append((0.5 * cheap, f"cheap, only {item.total:,} gold" if cheap >= 0.3 else ""))
    if item.name in SNOWBALL:
        out.append((-0.6, ""))
    return out


# ------------------------------------------------------------------ the suggestion

SITUATION_COUNTS = (0.15, 0.3, 0.6, 0.8, 0.9, 0.9)  # by how many finished items you have before it

LIKE_COUNTS = (1.5, 0.7, 0.4)  # what it counts that the player you follow builds an item first, second, third


@dataclass
class BuildRow:
    item: Item
    owned: bool
    pro_share: float | None  # in how many of the pros' games it was built, 0-1
    why: list[str]
    core_of: str = ""  # the player you build like, if it's one of their core items


@dataclass
class Build:
    champion: str
    rows: list[BuildRow]
    teams: Teams
    pro_games: int  # how many the shares are from; 0: ProBuilds couldn't be read, or no pro plays it
    keystone: int = 0  # they were all played with this one (0: mixed)
    like: str = ""  # the player it follows
    own_shares: bool = False  # the shares are from this player's games only
    start: list[Item] = field(default_factory=list)  # starting items, while you have nothing yet
    next: Item | None = None
    missing_gold: int | None = None
    buy_now: list[Item] = field(default_factory=list)
    behind: Behind | None = None  # the next items are for catching up with this opponent
    instead: Item | None = None  # everything's built: the best item that could take Guardian Angel's place for a while
    tips: list = field(default_factory=list)  # tips.py: what else to buy, and what to do about the enemies
    usual: list[Item] = field(default_factory=list)  # behind: what you'd build next if you weren't
    skills: spells.Skills | None = None  # which skill to max first
    left_out: tuple[Item, str] | None = None  # what the player or the pros usually build, and why you shouldn't now
    some_boots: bool = False  # you have boots, but it isn't known which


def same_style(pro: list[ProGame], keystone: int) -> tuple[list[ProGame], int]:
    """Only the games played with your keystone, if there are enough of them: (games, that keystone or 0)."""
    same = [g for g in pro if g.keystone == keystone] if keystone else []
    if len(same) >= ENOUGH_SAME_STYLE:
        return same, keystone
    return pro, 0


def usual_core(games: list[ProGame], items: Items, keystone: int) -> list[int]:
    """The up to three items one player builds in most of these games, in the order they usually have them."""
    games = [g for g in games if g.keystone == keystone] or games
    places: dict[int, list[int]] = {}
    for g in games:
        for n, item in enumerate(i for i in items.finished(g.items) if not i.boots):
            places.setdefault(item.id, []).append(n)
    often = sorted((i for i, at in places.items() if len(at) >= 0.5 * len(games)), key=lambda i: -len(places[i]))[:3]
    return sorted(often, key=lambda i: sum(places[i]) / len(places[i]))


def setups_from(games: list[ProGame], items: Items, runes: Runes) -> list[Setup]:
    """A player's latest games as setups: one per keystone, the most played first, with the page and the core
    items they usually had with it."""
    by_keystone: dict[int, list[ProGame]] = {}
    pages = {id(g): tidy(g.runes, runes) for g in games}
    for g in games:
        if pages[id(g)]:
            by_keystone.setdefault(g.keystone, []).append(g)
    out = []
    for keystone, played in by_keystone.items():
        page = Counter(tuple(pages[id(g)]) for g in played).most_common(1)[0][0]
        shards = Counter(tuple(g.shards) for g in played if tuple(pages[id(g)]) == page and all(g.shards)).most_common(1)
        out.append(Setup(list(page), usual_core(played, items, keystone), len(played), len(games),
                         round(100 * sum(g.won for g in played) / len(played)), list(shards[0][0]) if shards else [], source="latest"))
    return sorted(out, key=lambda s: -s.games)


@dataclass(frozen=True)
class Player:
    """Someone whose runes and builds you can take."""
    key: str  # "mid:<name in the address>", "pro:<name>", "dl:<name>" or "riot:<server>:<Riot ID>"
    name: str
    status: str = ""  # "Pro" or "Streamer"
    team: str = ""
    servers: str = ""
    games: int = 0  # known games on the champion
    tag: str = ""  # "#EUW", for an account you typed in

    @property
    def shown(self) -> str:
        return self.name + self.tag


def suggest(s: Situation, items: Items, pro: list[ProGame], overview: Overview | None,
            role_share: Callable[[int], dict[Lane, float]] | None = None, *, core: list[int] = (),
            like: str = "", overview_keystone: int = 0) -> Build | None:
    """Your build for this game, or None if nothing is known about the champion.

    core: the first items that go with your runes, in order. like: they're this player's (then they count
    more, but only the first one is safe from the others); this player's own games in `pro` also count more."""
    pro, style = same_style(pro, s.keystone)
    fits_runes = not (s.keystone and overview_keystone) or s.keystone == overview_keystone
    # ProBuilds doesn't say which role a game was in, but the opponent gives it away
    weights = [role_share(g.versus).get(s.lane, 0.0) if role_share and g.versus else 0.2 for g in pro]
    if sum(weights) < 0.15 * len(pro):  # pros don't play it in this role: still better than nothing
        weights = [1.0] * len(pro)
    if like and any(g.player == like for g in pro):
        weights = [w * (1.0 if g.player == like else 0.15) for g, w in zip(pro, weights)]
    total = sum(weights) if pro else 0
    seen: Counter[int] = Counter()
    together: Counter[frozenset[int]] = Counter()
    for g, w in zip(pro, weights):
        ids = [i.id for i in items.finished(g.items)]
        for n, cid in enumerate(ids):
            seen[cid] += w
            for other in ids[:n]:
                together[frozenset((cid, other))] += w
    pro_share = {i: n / total for i, n in seen.items()} if total else {}
    own_games = [g for g in pro if like and g.player == like]
    if own := len(own_games) >= ENOUGH_OWN_GAMES:  # shown instead: how often this player builds it
        often = Counter(i.id for g in own_games for i in items.finished(g.items))
        shown = {i: n / len(own_games) for i, n in often.items()}
    else:
        shown = pro_share

    players: dict[int, float] = {}
    first = items.finished(core)
    for n, i in enumerate(first or (items.finished(overview.core) if overview else [])):
        players[i.id] = (1.0 - 0.12 * n) * (1.0 if first or fits_runes else 0.5)
    if overview:
        for slot in overview.late:
            slot_games = sum(g for _i, _w, g in slot) or 1
            for cid, wins, games in slot:
                item = items.bought(cid)
                if item and item.finished and games >= 0.04 * slot_games:
                    better = (reliable_wr(100 * wins / games, games) - 50) / 50
                    players[item.id] = max(players.get(item.id, 0), min(0.75, 0.25 + games / slot_games + better) * (1.0 if fits_runes else 0.6))
    most = max(pro_share.values(), default=1.0)
    trust = 0.6 * min(1.0, len(pro) / ENOUGH_PRO_GAMES) if players else 1.0
    usual: dict[int, float] = {}
    for cid in {i for i, share in pro_share.items() if share >= 0.05} | set(players):
        usual[cid] = trust * pro_share.get(cid, 0) / most + (1 - trust) * players.get(cid, 0)
    if like:
        usual.update({i.id: 1.0 for i in first})
    if not usual:
        return None

    one, other = (items.by_name.get(n, 0) for n in ("Plated Steelcaps", "Mercury's Treads"))
    for a, b_ in ((one, other), (other, one)):  # whoever takes one of these can take the other: it depends on the enemies
        if a in usual and b_ in items.by_id:
            usual.setdefault(b_, 0.5 * usual[a])

    teams = read_teams(s, items)
    ahead = is_ahead(s, items)
    pointless = {cid: why for cid in usual if (why := useless(items.by_id[cid], teams))}
    matches: dict[int, list[tuple[float, str]]] = {}  # how everything fits with the items chosen so far
    bonus: dict[int, float] = {}

    def judge() -> None:
        have = tuple(sum(r.item.stats[n] for r in rows) for n in (2, 3))
        late = ahead if sum(not r.item.boots for r in rows) >= 2 else None  # the first two are for getting strong
        for cid in usual:
            matches[cid] = fits(items.by_id[cid], teams, have, late)
            bonus[cid] = sum(x for x, _why in matches[cid])
    b = s.behind
    lane_physical = damage_mix(b.champ, b.items, items, s.dealt)[0].physical if b else 0.5
    catch_up = {cid: catches_up(items.by_id[cid], b, lane_physical) for cid in usual} if b else {}

    owned = items.finished(s.me.items)
    rows = [BuildRow(i, True, shown.get(i.id), [], like if like and i in first else "") for i in owned]
    groups = {g for i in owned for g in i.groups}
    slots = 5 if s.lane == Lane.SUP else 7 if s.quest_done else 6  # the support item takes a place
    has_boots = any(i.boots for i in owned)
    if s.quest_done and not has_boots and not any(i in items.by_id and items.by_id[i].boots for i in s.me.items):
        has_boots, slots = True, slots - 1  # you have some, but it isn't known which: they're not in the list
    if not has_boots and not any(items.by_id[c].boots for c in usual):
        slots -= 1  # Cassiopeia

    def excluded(cid: int) -> bool:
        """Can't be combined with what's in the build: the game forbids it, or pros never do it."""
        if items.by_id[cid].groups & groups:
            return True
        for r in rows:
            if r.item.id == cid:
                return True
            if total:
                chance = seen[cid] * seen[r.item.id] / total  # how often you'd see both if they had nothing to do with each other
                if chance >= 3 * total / len(pro) and together[frozenset((cid, r.item.id))] < 0.25 * chance:
                    return True
        return False

    def catching_up() -> bool:
        return bool(b) and sum(not r.owned and not r.item.boots for r in rows) < CATCH_UP_ITEMS

    def score(cid: int, done: int) -> float:
        value = usual[cid] + SITUATION_COUNTS[min(done, 5)] * bonus[cid] * (0.4 + 0.6 * usual[cid])
        if ahead and done >= 2 and "saves_you" in items.by_id[cid].does:  # rare only because most games end before it
            value += SITUATION_COUNTS[min(done, 5)] * SECOND_LIFE * ahead.worth * 0.6 * (1 - usual[cid])
        behind = catching_up()
        if behind:
            value += sum(x for x, _why in catch_up[cid]) * (0.2 + 0.8 * usual[cid])
        if order and done < (len(order) if like and first else 2):  # the usual order of the first items, whatever the enemies are
            early = (LIKE_COUNTS[done] if like and first else 0.5) - 0.25 * abs(order.index(cid) - done) if cid in order[:3] else -0.2
            value += early * (0.5 if behind else 1)
        return value + 0.6 * started.get(cid, 0)

    order = [i.id for i in first or (items.finished(overview.core) if overview and fits_runes else []) if not i.boots]
    theirs = {i.id for i in first} if like else set()
    started = {}  # items you already have parts of, 0-1
    for cid in usual:
        total_cost = items.by_id[cid].total
        done_share = 1 - items.cost(cid, list(s.me.items)) / total_cost if total_cost else 0
        if done_share >= 0.3:
            started[cid] = done_share

    def add(cid: int) -> None:
        item = items.by_id[cid]
        reasons = sorted(matches[cid], reverse=True)
        if catching_up():
            lane = sorted(catch_up[cid], reverse=True)
            if any(w.startswith("protects") for _x, w in lane):  # says enough about their damage
                reasons = [r for r in reasons if not r[1].startswith("good against")]
            reasons = lane + reasons
        why = [w for x, w in reasons if w and x >= 0.12][:2]
        rows.append(BuildRow(item, False, shown.get(cid), why, like if cid in theirs else ""))
        groups.update(item.groups)

    while len(rows) < slots:
        judge()
        done = sum(not r.item.boots for r in rows)
        if not has_boots and not any(r.item.boots for r in rows):
            def boots_score(c: int) -> float:
                extra = sum(x for x, _why in catch_up[c]) if b else 0
                return (0.4 + 0.6 * usual[c]) * (1 + 0.8 * bonus[c] + extra) * (0.5 + usual[c])
            best = max((c for c in usual if items.by_id[c].boots), key=boots_score, default=None)
            # behind: the right boots are the cheapest protection there is
            now = done >= 1 or len(rows) == slots - 1 or b and protects(items.by_id[best], lane_physical) >= 0.4 if best else False
            if now:
                add(best)
                continue
        choice = [c for c in usual if not items.by_id[c].boots and not excluded(c)]
        if not choice:
            break
        sensible = [c for c in choice if c not in pointless or started.get(c, 0) >= 0.5
                  or like and order[:1] == [c] and not done and items.by_id[c].stats[4] >= 300  # their first one is good for more
                  or catching_up() and protects(items.by_id[c], lane_physical) >= 0.4]
        if not sensible:  # a tank's usual items all protect from the wrong damage: take the same kind of item for the right one
            for i in stand_ins(items, teams):
                usual.setdefault(i.id, 0.05)
                if b:
                    catch_up.setdefault(i.id, catches_up(i, b, lane_physical))
            judge()
            sensible = [c for c in usual if c not in choice and not items.by_id[c].boots and not excluded(c)]
        choice = sensible or choice
        add(max(choice, key=lambda c: score(c, done)))

    def left_out() -> tuple[Item, str] | None:
        """What you'd expect in this build, if this game speaks against it."""
        chosen = {r.item.id for r in rows}
        for cid in [i.id for i in first if like] + sorted((c for c in usual if shown.get(c, 0) >= 0.4), key=lambda c: -shown[c]):
            item = items.by_id[cid]
            if cid in chosen or item.boots or any(item.groups & r.item.groups for r in rows):
                continue
            worst, why = min(matches.get(cid) or [(0, "")])
            if cid in pointless or worst <= -0.2 and why:
                return item, pointless.get(cid) or why
        return None

    def instead_of_guardian_angel() -> Item | None:
        nonlocal rows
        everything = rows
        rows = [r for r in rows if r.item.name != "Guardian Angel"]
        if len(rows) == len(everything) or len(everything) < slots or not all(r.owned for r in everything):
            return None
        judge()
        choice = [c for c in usual if not items.by_id[c].boots and c not in pointless and items.by_id[c].name != "Guardian Angel" and not excluded(c)]
        best = max(choice, key=lambda c: score(c, 5), default=None)
        rows = everything
        return items.by_id[best] if best else None

    todo = [r for r in rows if not r.owned]
    if todo and started:  # nearly done with a later one: finish that first
        left = {r.item.id: items.cost(r.item.id, list(s.me.items)) for r in todo}
        nearest = min(todo, key=lambda r: left[r.item.id])
        if started.get(nearest.item.id, 0) >= 0.5 and left[nearest.item.id] <= left[todo[0].item.id] - 600:
            rows.remove(nearest)
            rows.insert(len(rows) - len(todo) + 1, nearest)

    build = Build(s.me.champ["name"], rows, teams, len(pro), style, like, own, behind=b)
    build.some_boots = has_boots and not any(r.item.boots for r in rows)
    build.next = next((r.item for r in rows if not r.owned), None)
    if build.next:
        build.left_out = left_out()
    else:
        build.instead = instead_of_guardian_angel()
    if b:
        normal = suggest(replace(s, behind=None), items, pro, overview, role_share, core=core, like=like, overview_keystone=overview_keystone)
        build.usual = [r.item for r in normal.rows if not r.owned]
    if overview and not owned and s.seconds < 90 and sum(items.by_id[i].total for i in s.me.items if i in items.by_id) < 400:
        build.start = [items.by_id[i] for i in overview.start if i in items.by_id]
    if build.next and s.gold is not None:
        have = list(s.me.items)
        build.missing_gold = max(0, items.cost(build.next.id, list(have)) - s.gold)
        if not build.start:
            def safe_first(i: Item) -> bool:
                return bool(b) and protects(i, lane_physical) >= 0.25
            build.buy_now = [items.by_id[i] for i in items.buy_now(build.next.id, s.gold, list(have), safe_first)]
    return build


# ------------------------------------------------------------------ loading

class BuildData:
    """Loads the files above ahead of time, with LiveData's threads and disk cache."""

    def __init__(self, live: LiveData, champions: list[dict], *, page: Callable[[str], bytes] | None = None):
        self.live = live
        self.champions = {c["key"]: c for c in champions}
        self.by_riot_id = {c["id"].lower(): c for c in champions}
        self.page = page or _get_bytes
        self.items: Items | None = None
        self.version = ""
        self.runes: Runes | None = None
        self.pro: dict[int, list[ProGame]] = {}
        self.mid: dict[int, MidPage] = {}  # MID.GG's page of a champion
        self.setups: dict[tuple[int, str], list[Setup]] = {}  # (champion, player key) -> their setups
        self.own_games: dict[tuple[int, str], list[ProGame]] = {}  # ... -> their latest games
        self.nothing: set[tuple[int, str]] = set()  # ... no or hardly any games on this champion found: not to be suggested
        self.few: dict[tuple[int, str], int] = {}  # ... how many they were
        self.looked: dict[tuple[int, str], int] = {}  # ... in how many of their latest matches we looked
        self.mains: dict[int, list[dict]] = {}  # champion -> the pros and streamers who mainly play it, see deeplol.read_mains
        self.streamers: list[tuple[str, str]] = []  # everyone on MID.GG: (name in the address, name)
        self.tags: dict[str, tuple[str, str]] = {}  # Riot ID in lower case -> (name, "Pro"/"Streamer"), players in your game
        known = live._read(PEOPLE_FILE)
        self.people = People(known[0] if known else None, lambda d: live._write(PEOPLE_FILE, d))
        self.deeplol = DeepLol(live.fetch, self.people, live.clock)
        self._locks: dict[str, threading.Lock] = {}  # one per account
        self._counts: dict[str, Counter] = {}  # account file -> games per champion
        self.typed: list[list[str]] = []  # players you typed in: [key, name]
        self.overview: dict[int, dict] = {}
        self.dealt: dict[int, Mix] = {}  # champion -> what its damage consists of
        self.played: dict[tuple[int, Lane, int, Lane | None], spells.Played] = {}  # (champion, lane, enemy or 0, their lane)
        self.abilities: dict[int, list[Ability]] = {}
        self.cooldowns: dict[str, int] = {}  # summoner spell -> seconds, without anything that shortens it
        self.failed: dict[str, str] = {}
        self.asked: dict[str, float] = {}
        self.misses: Counter = Counter()  # how many times in a row something failed
        self.finished: set[str] = set()  # tried at least once: trying again doesn't take away what's on the screen

    def _start(self, key: str, job: Callable[[], object], group: str = "now") -> None:
        """Do it in the background, once. If it fails, it's tried again when asked for: soon at first, then less often."""
        now, running = self.live.clock(), self.live._jobs.get(key)
        if running and not failed(running):  # done, or on its way
            if group == "now" and running.group == "later" and not running.done():
                self.live._once(key, job)  # needed right now after all
            return
        if now - self.asked.get(key, 0) >= RETRY_SECONDS[min(self.misses[key], len(RETRY_SECONDS)) - 1]:
            self.asked[key] = now

            def done(f) -> None:
                if self.live.closed:
                    return
                self.misses[key] = NOT_THERE if not_there(f) else self.misses[key] % NOT_THERE + 1 if failed(f) else 0
                self.finished.add(key)
                self.live.on_update()
            self.live._once(key, job, group).add_done_callback(done)

    def trouble(self) -> bool:
        """Did something fail that's worth another try soon?"""
        return any(0 < n < NOT_THERE for n in list(self.misses.values()))

    def try_again(self) -> None:
        """Without waiting any longer."""
        self.asked.clear()
        self.misses.clear()

    def prefetch(self, cid: int, like: tuple[str, str] = ("", "")) -> None:
        """Start loading everything about a champion (returns at once). like: the player's (key, name), see players()."""
        if cid not in self.champions:
            return
        self._start(f"pro:{cid}", lambda: self._load_pro(cid))
        self._start(f"overview:{cid}", lambda: self._load_overview(cid))
        self.prefetch_players(cid)
        self.prefetch_person(cid, like)

    def prefetch_damage(self, cid: int) -> None:
        """What an enemy's damage consists of, and which abilities deal it."""
        if cid in self.champions and cid not in self.dealt:
            self._start(f"damage:{cid}", lambda: self._load_damage(cid))
        self.prefetch_abilities(cid)

    def prefetch_abilities(self, cid: int) -> None:
        if cid in self.champions and cid not in self.abilities:
            self._start(f"abilities:{cid}", lambda: self._load_abilities(cid))

    def prefetch_played(self, cid: int, lane: Lane, enemies: dict[int, Lane | None]) -> None:
        """Which summoner spells players take on a champion, and what they max: in general, and against each of these enemies.
        enemies: champion -> the lane, if it's certain (else it's the one they usually play)."""
        if cid not in self.champions:
            return
        for enemy, place in ((0, None), *enemies.items()):
            if (cid, lane, enemy, place) not in self.played and (not enemy or enemy in self.champions):
                self._start(f"spells:{cid}:{lane.value}:{enemy}:{place.value if place else ''}",
                            lambda e=enemy, p=place: self._load_played(cid, lane, e, p))

    def _against(self, cid: int, lane: Lane, enemies: dict[int, Lane | None]) -> dict[str, spells.Played]:
        return {self.champions[e]["name"]: found for e, p in enemies.items() if (found := self.played.get((cid, lane, e, p)))}

    def spell_advice(self, cid: int, lane: Lane, enemies: dict[int, Lane | None], partner: tuple[str, tuple[str, ...]] = ("", ())
                     ) -> spells.SpellAdvice | str:
        """The summoner spells to take, "loading" or "failed"."""
        name, usual = self.champions[cid]["name"], self.played.get((cid, lane, 0, None))
        if usual:
            if advice := spells.advise(name, usual.spells, {n: p.spells for n, p in self._against(cid, lane, enemies).items()}, partner=partner):
                return advice
        elif f"spells:{cid}:{lane.value}:0:" not in self.finished:
            return "loading"
        o = read_overview(self.overview.get(cid), lane, self.live.rank)
        return (spells.usual_pair(name, o.spells, o.spell_games, o.games, lane) if o else None) or "failed"

    def skill_advice(self, cid: int, lane: Lane, enemies: dict[int, Lane | None]) -> spells.SkillAdvice | str:
        """Which skill to max first, "loading" or "failed"."""
        name, usual = self.champions[cid]["name"], self.played.get((cid, lane, 0, None))
        if usual:
            if advice := spells.advise_skills(name, usual, self._against(cid, lane, enemies)):
                return advice
        elif f"spells:{cid}:{lane.value}:0:" not in self.finished:
            return "loading"
        o = read_overview(self.overview.get(cid), lane, self.live.rank)
        return (spells.usual_skills(name, o.skills, o.path) if o else None) or "failed"

    def prefetch_cooldowns(self) -> None:
        if not self.cooldowns:
            self._start("cooldowns", self._load_cooldowns)

    def prefetch_person(self, cid: int, like: tuple[str, str], group: str = "now") -> None:
        if like[0] and cid in self.champions:
            self._start(f"person:{cid}:{like[0]}", lambda: self._load_person(cid, *like), group)

    def prefetch_players(self, cid: int, group: str = "now") -> None:
        """Who plays this champion a lot, for the "build like" menu."""
        if cid in self.champions:
            self._start(f"mid:{cid}", lambda: self._load_mid(cid), group)
            self._start(f"mains:{cid}", lambda: self._load_mains(cid), group)

    def prefetch_people(self) -> None:
        """Everyone you could build like, and a few new faces every day."""
        self._start("streamers", self._load_streamers, "later")
        self._start("people", self._load_people, "later")

    def look_up(self, riot_ids: list[str], platform: str) -> None:
        """Is one of these players a pro or streamer? The answers go to `tags`."""
        for riot_id in riot_ids:
            acc = account(riot_id, platform)
            if acc:
                self._start(f"tag:{acc.key}", lambda a=acc: self._load_tag(a), "later")

    def _tried(self, cid: int, key: str) -> bool:
        keys = [f"pro:{cid}", f"overview:{cid}"] + ([f"person:{cid}:{key}"] if key else [])
        return all(k in self.finished or self._done(k) for k in keys)

    def ready(self, cid: int, key: str = "") -> bool:
        """Is there enough for a suggestion? (Everything tried, at least one source worked.)"""
        return bool(self.items and self._tried(cid, key)
                    and (self.pro.get(cid) or self.overview.get(cid) or self.setups.get((cid, key))))

    def gave_up(self, cid: int, key: str = "") -> bool:
        return self._tried(cid, key) and not self.ready(cid, key)

    def _done(self, key: str) -> bool:
        job = self.live._jobs.get(key)
        return bool(job and job.done())

    def players(self, cid: int) -> list[Player]:
        """The pros and streamers who really play this champion, most games first: who mainly plays it (DeepLoL),
        has a page about it on MID.GG, or has several of the latest games on ProBuilds. Not everyone who once did."""
        found: dict[str, Player] = {}

        def add(key: str, name: str, games: int, status: str) -> None:
            low = name.lower()
            person = self.people.known.get(low)
            if person:  # DeepLoL writes the names properly, and knows what they are
                name, status = person.name, person.status
            if games > 0 and (cid, key) not in self.nothing and (low not in found or key.startswith("mid:")):
                games = max(games, found[low].games if low in found else 0)
                found[low] = Player(key, name, status, person.team if person else "", _servers(person), games)

        mains: Counter[str] = Counter()  # some have several accounts
        for m in self.mains.get(cid, []):
            mains[m["name"]] += m["games"]
        for name, n in mains.items():
            add(f"dl:{name}", name, n, "")
        for name, n in Counter(g.player for g in self.pro.get(cid, []) if g.player).items():
            if n >= PRO_PLAYS_IT:
                add(f"pro:{name}", name, n, "Pro")
        for name, n in self.people.playing(cid):
            if n >= PLAYS_IT:
                add(f"dl:{name}", name, n, "")
        for slug, name, n in self.mid[cid].players if cid in self.mid else []:
            add(f"mid:{slug}", name, n, "Streamer")
        for key, name in {key.lower(): (key, name) for key, name in reversed(self.typed)}.values():  # the same account only once
            if key.startswith("riot:") and (games := self._typed_games(key, cid)) >= PLAYS_IT:
                p = self.people.owner(key)
                found[key] = Player(key, name, p.status if p else "", p.team if p else "", _server(key), games, "#" + key.rpartition("#")[2])
        return sorted(found.values(), key=lambda p: (-p.games, p.name.lower()))

    def not_seen_on(self, cid: int) -> list[Player]:
        """Known pros and streamers who don't play this champion, as far as it's known: that's only certain after
        looking through their latest matches (see prefetch_person)."""
        playing = {p.name.lower() for p in self.players(cid)}
        streamers = {name.lower(): (f"mid:{slug}", name) for slug, name in self.streamers}
        out = [Player(streamers.pop(low, (f"dl:{p.name}", ""))[0], p.name, p.status, p.team, _servers(p))
               for low, p in list(self.people.known.items())]
        out += [Player(key, name, "Streamer") for key, name in streamers.values()]
        return [p for p in out if p.name.lower() not in playing]

    def found_games(self, cid: int, key: str) -> bool | None:
        """Does this player have games on the champion? None: still looking."""
        if not self._done(f"person:{cid}:{key}"):
            return None
        return bool(self.setups.get((cid, key)))

    def hardly_plays(self, cid: int, key: str, name: str) -> str:
        """Why a player can't be chosen: "Canyon has only 1 game on Darius in the latest 60 matches"."""
        few, looked = self.few.get((cid, key), 0), self.looked.get((cid, key), 0)
        return (f"{name} has {f'only {few}' if few else 'no'} game{'s' if few != 1 else ''} on {self.champions[cid]['name']}"
                + (f" in the latest {looked} matches" if looked else ""))

    def advice(self, cid: int, lane: Lane, like: tuple[str, str] = ("", "")) -> Advice | None:
        """The rune page for this champion, like the chosen player (key, name) if there is one."""
        key, name = like
        if not self.runes or not self.ready(cid, key):
            return None
        o = read_overview(self.overview.get(cid), lane, self.live.rank)
        ugg = None
        if o and (order := tidy(o.runes, self.runes)):
            ugg = Setup(order, games=o.rune_games, total=o.games, shards=o.shards, source="u.gg")
        games = self.pro.get(cid, [])
        if key.startswith("pro:"):
            games = [g for g in games if g.by(key, name)] or games
        return advise(lane, player=name, player_setups=self.setups.get((cid, key), []),
                      keystones=Counter(g.keystone for g in games if g.keystone), ugg=ugg,
                      ugg_name=f"u.gg's {RANK_LABELS.get(o.rank, '')} players" if o else "", mid=self.mid.get(cid))

    def suggest(self, s: Situation, like: tuple[str, str] = ("", "")) -> Build | None:
        cid, (key, name) = s.me.champ["key"], like
        if not self.ready(cid, key):
            return None
        s = replace(s, dealt=self.dealt, abilities=self.abilities)
        advice = self.advice(cid, s.lane, like)
        if not s.keystone and advice:  # the game is still loading: assume you took the suggested page
            s = replace(s, keystone=advice.page.keystone)
        overview = read_overview(self.overview.get(cid), s.lane, self.live.rank)
        ugg_runes = tidy(overview.runes, self.runes) if overview and self.runes else None
        ugg_keystone = ugg_runes[0] if ugg_runes else 0
        theirs = self.setups.get((cid, key), [])
        own = self.own_games.get((cid, key), [])
        core: list[int] = []
        if theirs:
            core = next((x for x in theirs if x.keystone == s.keystone), theirs[0]).items
        elif key.startswith("pro:"):
            core = usual_core([g for g in self.pro.get(cid, []) if g.by(key, name)], self.items, s.keystone)
        elif s.keystone and s.keystone != ugg_keystone and cid in self.mid:  # u.gg's core is for other runes
            core = next((x.items for x in self.mid[cid].setups if x.keystone == s.keystone and x.lane in ("", s.lane.value)), [])
        # their games: from their own matches if they were found (with everything about them), else the ones on ProBuilds
        pro = [replace(g, player=name) if key and g.by(key, name) else g for g in self.pro.get(cid, []) if not (own and g.by(key, name))] + own
        return suggest(s, self.items, pro, overview, self.live.role_share, core=core,
                       like=name if theirs or key and any(g.player == name for g in pro) else "", overview_keystone=ugg_keystone)

    # ---- in the background

    def _load_items(self) -> Items:
        version = self.live.riot_version or self.live.fetch(f"{DDRAGON}/api/versions.json")[0]
        name = f"items_{version}.json"
        cached = self.live._read(name)
        raw = cached[0] if cached else self.live.fetch(f"{DDRAGON}/cdn/{version}/data/en_US/item.json")
        items = Items(raw)
        if not cached:
            keep = ("name", "description", "gold", "tags", "maps", "from", "into", "stats", "depth", "specialRecipe")
            slim = {k: {n: v[n] for n in keep if n in v} for k, v in raw["data"].items() if v.get("maps", {}).get("11")}
            self._forget("items_*.json")
            self.live._write(name, {"data": slim})
        self.version, self.items = version, items
        return items

    def _get_items(self) -> Items:
        return self.items or self.live._once("items", self._load_items, "shared").result()

    def _load_runes(self) -> Runes:
        self._get_items()  # finds out the version
        name = f"runes_{self.version}.json"
        cached = self.live._read(name)
        raw = cached[0] if cached else self.live.fetch(f"{DDRAGON}/cdn/{self.version}/data/en_US/runesReforged.json")
        runes = Runes(raw)
        if not cached:
            self._forget("runes_*.json")
            self.live._write(name, [{"id": t["id"], "name": t["name"], "slots": [
                {"runes": [{k: r[k] for k in ("id", "name", "icon")} for r in slot["runes"]]} for slot in t["slots"]]} for t in raw])
        self.runes = runes
        return runes

    def _get_runes(self) -> Runes:
        return self.runes or self.live._once("runes", self._load_runes, "shared").result()

    def _forget(self, pattern: str) -> None:
        for old in self.live.dir.glob(pattern):
            try:
                old.unlink()
            except OSError:
                pass

    def _site(self, name: str, url: str, file: str, read: Callable[[str], object]):
        """Read a page of ProBuilds or MID.GG with `read`; what it returns is kept on disk."""
        try:
            found = read(self.page(url).decode("utf-8", "replace"))
        except NotFound:
            raise
        except Exception as exc:
            self.failed[name] = f"{type(exc).__name__}: {exc}"
            raise
        self.failed.pop(name, None)
        if file:
            self.live._write(file, found)
        return found

    def _mid_site(self, path: str, file: str, read: Callable[[str], object], cid: int):
        champ = self.champions[cid]
        try:
            return self._site("MID.GG", MID + path.format(champ["id"]), file, read)
        except NotFound:  # Riot's id for Wukong is MonkeyKing: the site may use the name
            name = re.sub(r"[^A-Za-z]", "", champ["name"])
            if name == champ["id"]:
                raise
            return self._site("MID.GG", MID + path.format(name), file, read)

    def _load_mid(self, cid: int) -> None:
        file = f"mid3_{cid}.json"  # earlier versions saved wrong numbers of games ("mid_"), and everyone who once played it ("mid2_")
        self._forget(f"mid_{cid}.json")
        self._forget(f"mid2_{cid}.json")
        cached = self.live._read(file)
        if not cached or cached[1] >= MID_FRESH_HOURS * 3600 or _misread(p[1] for p in cached[0]["players"]):
            runes, items = self._get_runes(), self._get_items()

            def read(page: str) -> dict:
                found = read_mid(page, runes, items)
                if not found.setups and not found.players:
                    raise ValueError("no setups found on the page")
                return {"setups": [vars(s) for s in found.setups], "players": found.players}
            try:
                data = self._mid_site("/champion/{}", file, read, cid)
            except Exception:
                if not cached:
                    raise
                data = cached[0]
                self.failed.pop("MID.GG", None)
        else:
            data = cached[0]
        self.mid[cid] = MidPage([Setup(**s) for s in data["setups"]], [tuple(p) for p in data["players"]])

    def _load_mains(self, cid: int) -> None:
        file = f"mains_{cid}.json"
        with self._locks.setdefault(file, threading.Lock()):  # a chosen player may need it at the same moment
            cached = self.live._read(file)
            if not cached or cached[1] >= MID_FRESH_HOURS * 3600:
                try:
                    cached = (self.deeplol.mains(cid), 0.0)
                    self.live._write(file, cached[0])
                    self.people.save()
                except Exception:  # noqa: BLE001 - the ones from last time are still fine
                    if not cached:
                        raise
            self.mains[cid] = cached[0]

    def _load_person(self, cid: int, key: str, name: str) -> None:
        """One player on one champion: their latest matches (DeepLoL), and for streamers MID.GG's summary."""
        runes, items = self._get_runes(), self._get_items()
        slug = key[4:] if key.startswith("mid:") else ""
        usual = self._mid_setups(cid, slug, runes, items) if slug else []
        for kind, known, load in (("pro:", self.pro, self._load_pro), ("dl:", self.mains, self._load_mains)):
            if key.startswith(kind) and cid not in known:  # that's where their matches or accounts are
                try:
                    load(cid)
                except Exception:  # noqa: BLE001 - then without
                    pass
        found: dict[str, dict] = {}  # match -> what they did
        looked, problem = 0, None
        theirs = [] if key.startswith("riot:") else [g for g in self.pro.get(cid, []) if g.by(key, name)]
        if ids := [g.match for g in theirs if g.match][:WANTED_GAMES]:  # ProBuilds says which matches they were
            found, problem = self._matches(cid, ids)
            looked = len(ids)
        if len(found) < ENOUGH_OWN_GAMES:
            for acc, puuid in self._accounts(cid, key, name)[:4]:
                try:
                    data = self._account(acc, cid, puuid)
                except (NotFound, ValueError):  # renamed, or typed wrong
                    continue
                except Exception as exc:  # noqa: BLE001
                    problem = exc
                    continue
                looked += data["looked"]
                found.update({g["id"]: g for g in data["games"] if g["champion"] == cid})
                for champion, n in Counter(g["champion"] for g in data["games"]).items():
                    self.people.has_games(name, champion, n)
                if len(found) >= WANTED_GAMES:
                    break
        games = sorted(found.values(), key=lambda g: -g["time"])
        if problem:
            self.failed["DeepLoL"] = f"{type(problem).__name__}: {problem}"
            if not games and not usual:
                raise problem
        elif len(games) < FEWEST_GAMES and not usual and not key.startswith("riot:"):
            self.people.has_only(name, cid, len(games))
            self.few[cid, key], games = len(games), []
        self.people.save()
        recent = [g for g in games if g["time"] > self.live.clock() - 120 * 86400]
        games = [ProGame(g["versus"], [i for i in g["items"] if i in items.by_id], name, g["runes"][0], g["runes"], g["shards"], g["won"], g["id"])
                 for g in (recent if len(recent) >= ENOUGH_OWN_GAMES else games)[:WANTED_GAMES]]
        own = setups_from(games, items, runes)
        self.own_games[cid, key], self.looked[cid, key] = games, looked
        self.setups[cid, key] = own if sum(s.games for s in own) >= ENOUGH_OWN_GAMES or not usual else usual
        if not self.setups[cid, key] and not problem and len(theirs) < PRO_PLAYS_IT:
            self.nothing.add((cid, key))

    def _accounts(self, cid: int, key: str, name: str) -> list[tuple[Account, str]]:
        """Where to look for a player's matches: [(account, its id on DeepLoL if known)], the most promising first."""
        if key.startswith("riot:"):
            acc = account(key.split(":", 2)[2], key.split(":", 2)[1])
            return [(acc, "")] if acc else []
        found = [(Account(*m["account"]), m["puuid"]) for m in sorted(self.mains.get(cid, []), key=lambda m: -m["games"]) if m["name"].lower() == name.lower()]
        if not found:
            found = self._named_accounts(name)
        found += [(a, "") for a in [*self.people.accounts(name), *(self._mid_accounts(key[4:]) if key.startswith("mid:") else [])]]
        first: dict[str, tuple[Account, str]] = {}
        for acc, puuid in found:
            first.setdefault(acc.key, (acc, puuid))
        return list(first.values())

    def _named_accounts(self, name: str) -> list[tuple[Account, str]]:
        file = f"accounts_{zlib.crc32(name.lower().encode()):08x}.json"
        cached = self.live._read(file)
        if not cached or cached[1] >= STREAMERS_FRESH_HOURS * 3600:
            try:
                cached = ([[a.platform, a.name, a.tag, puuid] for a, puuid in self.deeplol.accounts(name)], 0.0)
                self.live._write(file, cached[0])
            except Exception:  # noqa: BLE001 - then only the ones that are known already
                pass
        return [(Account(*a[:3]), a[3]) for a in cached[0]] if cached else []

    def _matches(self, cid: int, ids: list[str]) -> tuple[dict[str, dict], Exception | None]:
        """What a pro did in these matches from ProBuilds. Every match is downloaded only once."""
        file = f"pro_matches_{cid}.json"
        with self._locks.setdefault(file, threading.Lock()):
            cached = self.live._read(file)
            known = cached[0] if cached else {}
            new, problem = self.deeplol.played([i for i in ids if i not in known], cid)
            if new:
                on_the_page = {g.match for g in self.pro.get(cid, [])}
                known = {i: g for i, g in {**known, **new}.items() if i in on_the_page or i in ids}
                self.live._write(file, known)
        return {i: known[i] for i in ids if i in known}, problem

    def _account(self, acc: Account, cid: int, puuid: str = "") -> dict:
        """An account's latest games, on all champions: read once, good for every champion."""
        file = _account_file(acc)
        with self._locks.setdefault(file, threading.Lock()):  # two champions asking for the same player: the second one finds it done
            cached = self.live._read(file)
            data = cached[0] if cached else None
            if data and cached[1] < PERSON_FRESH_HOURS * 3600 and (
                    data["looked"] >= PAGES * MATCHES_AT_ONCE or data["looked"] % MATCHES_AT_ONCE
                    or sum(g["champion"] == cid for g in data["games"]) >= WANTED_GAMES):
                return data
            try:
                data = self.deeplol.latest(acc, cid, data, puuid)
            except Exception:  # noqa: BLE001 - the site is down: the matches from last time are still fine
                if not data:
                    raise
                return data
            self.failed.pop("DeepLoL", None)
            self.live._write(file, data)
            self._counts[file] = Counter(g["champion"] for g in data["games"])
            return data

    def _typed_games(self, key: str, cid: int) -> int:
        """How many games an account you typed in has on a champion, as far as its matches were read."""
        acc = account(key.split(":", 2)[2], key.split(":", 2)[1])
        if not acc:
            return 0
        file = _account_file(acc)
        if file not in self._counts:
            cached = self.live._read(file)
            self._counts[file] = Counter(g["champion"] for g in cached[0]["games"]) if cached else Counter()
        return self._counts[file][cid]

    def _mid_setups(self, cid: int, slug: str, runes: Runes, items: Items) -> list[Setup]:
        file = f"like_{cid}_{slug.lower()}.json"
        cached = self.live._read(file)
        if cached and cached[1] < MID_FRESH_HOURS * 3600:
            return [Setup(**s) for s in cached[0]]
        try:
            return [Setup(**s) for s in self._mid_site(
                f"/streamer/{slug}/{{}}", file, lambda page: [vars(s) for s in read_mid(page, runes, items).setups], cid)]
        except NotFound:  # hardly played by them: there's no page
            self.live._write(file, [])
        except Exception:  # noqa: BLE001 - the site is down (see `failed`)
            if cached:
                self.failed.pop("MID.GG", None)
                return [Setup(**s) for s in cached[0]]
        return []

    def _mid_accounts(self, slug: str) -> list[Account]:
        file = f"profile_{slug.lower()}.json"
        cached = self.live._read(file)
        if not cached or cached[1] >= STREAMERS_FRESH_HOURS * 3600:
            try:
                cached = (self._site("MID.GG", f"{MID}/streamer/{slug}", file, read_profiles), 0.0)
            except Exception:  # noqa: BLE001
                pass
        return [Account(*a) for a in cached[0]] if cached else []

    def _load_streamers(self) -> None:
        file = "streamers.json"
        cached = self.live._read(file)
        if not cached or cached[1] >= STREAMERS_FRESH_HOURS * 3600 or _misread(p[1] for p in cached[0]):
            try:
                found = self._site("MID.GG", f"{MID}/streamers", "", read_streamers)
                if found:
                    self.live._write(file, found)
                    cached = (found, 0.0)
            except Exception:
                if not cached:
                    raise
        self.streamers = [(slug, name) for slug, name in cached[0]] if cached else []

    def _load_people(self) -> None:
        """Once a day, look at who was in some pros' latest matches."""
        cached = self.live._read("people_day.json")
        if not cached or cached[1] >= NEW_PEOPLE_HOURS * 3600:
            self.deeplol.get_to_know()
            if self.people.known:
                self.live._write("people_day.json", len(self.people.known))

    def _load_tag(self, acc: Account) -> None:
        person = self.people.who(acc)
        who = (person.name, person.status) if person else None
        if not who:
            tag = self.deeplol.summoner(acc)[1]
            who = tag[:2] if tag else None
        if who:
            self.tags[acc.riot_id.lower()] = who
            self.people.save()

    def _load_pro(self, cid: int) -> None:
        with self._locks.setdefault(f"pro_{cid}", threading.Lock()):  # a chosen pro may need it at the same moment
            self._read_pro(cid)

    def _read_pro(self, cid: int) -> None:
        file = f"pro_{cid}.json"
        cached = self.live._read(file)
        items = self._get_items()
        try:
            runes = self._get_runes()
        except Exception:  # noqa: BLE001 - then without keystones
            runes = None
        if cached and cached[1] < PRO_FRESH_HOURS * 3600 and all(len(g) == 5 for g in cached[0]):
            self.pro[cid] = _pro_games(cached[0])
            return

        def read(page: str) -> list:
            games = read_probuilds(page, items, runes)
            if not games:
                raise ValueError("no games found on the page")
            return [[g.versus, g.items, g.player, g.keystone, g.match] for g in games]
        try:
            games = self._site("ProBuilds", PROBUILDS + self.champions[cid]["id"], file, read)
        except Exception:
            if not cached:
                raise
            games = cached[0]  # older games are still fine
            self.failed.pop("ProBuilds", None)
        self.pro[cid] = _pro_games(games)

    def _load_damage(self, cid: int) -> None:
        file, champ = f"damage_{cid}.json", self.champions[cid]
        cached = self.live._read(file)
        if not cached or cached[1] >= DAMAGE_FRESH_HOURS * 3600 or "amount" not in cached[0]:
            name = "wukong" if champ["id"] == "MonkeyKing" else champ["id"].lower()
            try:
                cached = (self._site("LoLalytics", LOLALYTICS.format(name), file, lambda page: vars(read_damage(page))), 0.0)
            except Exception:
                if not cached:
                    raise
                self.failed.pop("LoLalytics", None)
        self.dealt[cid] = Mix(**cached[0])

    def _load_played(self, cid: int, lane: Lane, enemy: int, place: Lane | None) -> None:
        def name(c: int) -> str:
            return self.champions[c]["id"].lower().replace("monkeyking", "wukong")
        file = f"played_{cid}_{lane.value}_{enemy}{f'_{place.value}' if place else ''}.json"
        cached = self.live._read(file)
        if not cached or cached[1] >= DAMAGE_FRESH_HOURS * 3600:
            url = (LOLALYTICS_VS.format(name(cid), name(enemy)) if enemy else LOLALYTICS.format(name(cid))) + f"?lane={spells.LANES[lane]}"
            self._forget("taken_*.json")  # what v2.2.12 kept
            try:
                cached = self._site("LoLalytics", url + (f"&vslane={spells.LANES[place]}" if place else ""), file, spells.read_played), 0.0
            except Exception:
                if not cached:
                    raise
                self.failed.pop("LoLalytics", None)
        self.played[cid, lane, enemy, place] = spells.as_played(cached[0], lane)

    def _load_cooldowns(self) -> None:
        self._get_items()  # finds out the version
        file = f"spells_{self.version}.json"
        cached = self.live._read(file)
        found = cached[0] if cached else {key: int(v["cooldown"][0]) for key, v in self.live.fetch(
            f"{DDRAGON}/cdn/{self.version}/data/en_US/summoner.json")["data"].items() if v.get("cooldown")}
        if not cached:
            self._forget("spells_*.json")
            self.live._write(file, found)
        self.cooldowns = found

    def _load_abilities(self, cid: int) -> None:
        self._get_items()  # finds out the version
        file, champ = f"abilities_{self.version}_{cid}.json", self.champions[cid]["id"]
        cached = self.live._read(file)
        if cached:
            self.abilities[cid] = [Ability(key, name, picture, tuple(deals)) for key, name, picture, deals in cached[0]]
            return
        found = read_abilities(self.live.fetch(f"{DDRAGON}/cdn/{self.version}/data/en_US/champion/{champ}.json")["data"][champ])
        self._forget(f"abilities_*_{cid}.json")
        self.live._write(file, [[a.key, a.name, a.picture, a.deals] for a in found])
        self.abilities[cid] = found

    def _load_overview(self, cid: int) -> None:
        patch = self.live.patch_ready().result()
        self._get_items()
        name = f"build_{patch}_{self.live.rank}_{cid}.json"
        cached = self.live._read(name)
        if cached and cached[1] < OVERVIEW_FRESH_HOURS * 3600:
            self.overview[cid] = cached[0]
            return
        raw = self.live.fetch(f"{BASE}/overview/{patch}/ranked_solo_5x5/{cid}/1.5.0.json")
        ranks = raw[WORLD]
        slim = {WORLD: {r: {role: entry[:1] for role, entry in ranks[r].items()}
                        for r in dict.fromkeys((self.live.rank, EMERALD_PLUS, "8")) if ranks.get(r)}}
        self.overview[cid] = slim
        self.live._write(name, slim)

    # ---- pictures

    def icon(self, item: Item, send: Callable[[str, bytes], None]) -> None:
        """Load an item's picture (disk, else Riot) and hand it to `send`."""
        self._picture(icon_name(item), f"{DDRAGON}/cdn/{self.version}/img/item/{item.id}.png", send)

    def rune_icon(self, rune, send: Callable[[str, bytes], None]) -> None:
        self._picture(f"rune {rune.id}", f"{DDRAGON}/cdn/img/{rune.icon}", send)

    def tree_icon(self, tree: int, send: Callable[[str, bytes], None]) -> None:
        self._picture(f"tree {tree}", f"{DDRAGON}/cdn/img/{self.runes.tree_icons[tree]}", send)

    def ability_icon(self, ability: Ability, send: Callable[[str, bytes], None]) -> None:
        self._picture(ability_name(ability), f"{DDRAGON}/cdn/{self.version}/img/{quote(ability.picture)}", send)

    def spell_icon(self, spell: str, send: Callable[[str, bytes], None]) -> None:
        """A summoner spell's. (Its version is known once the items are loaded.)"""
        if self.version:
            self._picture(f"spell {spell}", f"{DDRAGON}/cdn/{self.version}/img/spell/{spell}.png", send)

    def _picture(self, name: str, url: str, send: Callable[[str, bytes], None]) -> None:
        def job() -> None:
            path = self.live.dir.parent / "icons" / f"{name.replace(' ', '_')}.png"
            if not path.exists():
                data = self.page(url)
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data)
            send(name, path.read_bytes())
            self.live.on_update()
        self.live._once(f"icon:{name}", job, "later")


_SERVER_NAMES = {platform: name for name, platform in SERVERS.items()}


def _misread(names) -> bool:
    """Saved by the first version, which took the picture's description for the name ("Canyon avatar")."""
    return any(name.endswith(" avatar") for name in names)


def _pro_games(saved: list[list]) -> list[ProGame]:
    """Earlier versions didn't save which match it was."""
    return [ProGame(*g[:4], match=g[4] if len(g) > 4 else "") for g in saved]


def _servers(p: Person | None) -> str:
    return "/".join(dict.fromkeys(_SERVER_NAMES.get(a[0], a[0]) for a in p.accounts)) if p else ""


def _server(key: str) -> str:
    platform = key.split(":")[1]
    return _SERVER_NAMES.get(platform, platform)


def _account_file(acc: Account) -> str:
    return f"account_{re.sub(r'[^a-z0-9]+', '-', acc.key)}_{zlib.crc32(acc.key.encode()):08x}.json"


def icon_name(item: Item) -> str:
    return f"item {item.id}"
