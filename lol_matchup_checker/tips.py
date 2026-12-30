"""Tips for the running game: what to buy besides the next item, and what to do about the enemies.

Every tip has to say what to do (or it's only INFO), and has to be certain from what the game shows (who has bought
what, your gold and runes) or from what a champion or item can do. Nothing general, and nothing about the map or what
an enemy could be doing.

Each one is of a kind (KINDS). Whoever doesn't want a kind throws it away with its X, and it's never shown again
until it's taken out of the garbage bin under Options.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass

from .builds import HEALERS, Build, Item, Items, Situation, bought_way, labels
from .data import Lane
from .player import damage, is_tank

IMPORTANT, USEFUL, INFO = range(3)
GROUPS = ("Important", "Useful", "Info")
ENOUGH = 4  # with so many important and useful tips, the others are left out

KINDS = {  # what they're called in the garbage bin. The names on the left are saved: don't change them
    "ahead": "An enemy is far ahead",
    "healing": "Nobody on your team cuts their healing",
    "damage": "Most enemies deal the same kind of damage",
    "against": "They're buying armor or magic resist against you",
    "boots": "You still have no boots",
    "full": "Sell your starting item, your inventory is full",
    "elixir": "Your build is done: buy an elixir",
    "guardian": "Swap Guardian Angel while it's on cooldown",
    "hold": "Quicksilver Sash against ultimates that hold you",
    "stacks": "An enemy with Mejai's Soulstealer",
    "survive": "Enemies who can survive a kill",
    "shield": "Enemies who can block an ability",
    "camouflage": "Enemies control wards reveal",
    "your_healing": "Enemies who cut your healing",
    "invisible": "Enemies control wards don't reveal",
    "cut": "Your team already cuts their healing",
    "team": "What your team doesn't have",
}

MAGICAL_FOOTWEAR = 8304  # you get boots later, and can't buy any before
BOOTS_BY = 600  # seconds
SAVES = ("Guardian Angel", "Zhonya's Hourglass")
SPELL_SHIELDS = ("Banshee's Veil", "Edge of Night")
PROTECTED = 30  # so much armor or magic resist from items is no accident
HOLD_FROM = 360  # seconds: nobody has an ultimate before

# From wiki.leagueoflegends.com (Stealth, Types of Crowd Control and the champions' pages), December 2026.
# Control wards show camouflaged champions, but not invisible ones:
CAMOUFLAGED = frozenset("Akshan Evelynn Pyke Rengar Senna Twitch Viego".split())
INVISIBLE = frozenset("Akali Khazix MonkeyKing Shaco Talon Teemo Vayne".split())  # (not the ones who are only for a moment)
# Their ultimate suppresses: Quicksilver removes that (Malzahar's still does damage), Cleanse doesn't
HOLDERS = frozenset("Malzahar Skarner Urgot Warwick".split())
FREE_THEMSELVES = frozenset("Alistar Briar Gangplank Kled Milio Olaf Rengar".split())  # with an ability of their own


@dataclass(frozen=True)
class Tip:
    kind: str
    group: int
    title: str
    more: str = ""  # below it, if there's room
    item: Item | None = None  # its picture: an item, ...
    who: str = ""  # ... or a champion, as they're called in this game
    why: str = ""  # only when you point at it


def tips(s: Situation, build: Build, items: Items, thrown_away: Collection[str] = ()) -> list[Tip]:
    """The most important first."""
    found = [_ahead(s, build, items), _healing(s, build, items), _damage(build), _against(s, build, items), _boots(s, build, items),
             _full(s, build, items), _elixir(s, build, items), _guardian(s, build, items), _hold(s, items), _stacks(s, items), _survive(s, items), _shield(s, items),
             _camouflage(s, items), _your_healing(s, items), _invisible(s), _team(s, build)]
    return sorted((t for t in found if t and t.kind not in thrown_away), key=lambda t: t.group)


def fitting(found: list[Tip], rows: int) -> list[Tip]:
    """What to show of them if there's room for so many."""
    if sum(t.group != INFO for t in found) >= ENOUGH:
        found = [t for t in found if t.group != INFO]
    return found[:rows]


# ---- parts of sentences, and items

def _list(names: list[str]) -> str:
    names = names[:2] + [f"{len(names) - 2} more"] if len(names) > 3 else names
    return ", ".join(names[:-1]) + (" and " if len(names) > 1 else "") + names[-1]


def _s(names: list[str]) -> str:
    """He heals, they heal."""
    return "s" if len(names) == 1 else ""


def _who(s: Situation, which: Callable) -> list[str]:
    """The enemies this is true for."""
    return [name for f, name in zip(s.enemies, labels(s.enemies)) if which(f)]


def _owners(s: Situation, items: Items, names: tuple[str, ...]) -> list[tuple[str, Item]]:
    wanted = {items.by_name.get(n) for n in names}
    return [(who, items.by_id[c]) for f, who in zip(s.enemies, labels(s.enemies)) for c in dict.fromkeys(f.items) if c in wanted and c in items.by_id]


def _whose(found: list[tuple[str, Item]]) -> str:
    what = list(dict.fromkeys(i.name for _who, i in found))
    return f"With {what[0]}." if len(what) == 1 else ", ".join(f"{who}: {i.name}" for who, i in found[:2])


def _parts(item: Item, items: Items) -> list[Item]:
    out = []
    for cid in item.parts:
        if part := items.by_id.get(cid):
            out += [part, *_parts(part, items)]
    return out


def _first_step(s: Situation, build: Build, items: Items, wanted: Callable[[Item], bool]) -> tuple[Item, Item] | None:
    """The next item of the build that does this, and its cheapest part that already does: (part, item).
    None if there's nothing left to buy for it: it isn't in the build, or you have such a part."""
    for row in build.rows:
        if not row.owned and wanted(row.item):
            parts = [p for p in _parts(row.item, items) if wanted(p)]
            if any(p.id in s.me.items for p in parts):
                return None
            return min(parts, key=lambda p: p.total, default=row.item), row.item
    return None


def _on_the_way(part: Item, item: Item) -> str:
    return "" if part is item else f", part of {item.name}"


def cuts_healing(ids: list[int], items: Items) -> bool:
    return any("wounds" in i.does for c in ids if (i := items.by_id.get(c)))


# ---- what to buy

def _ahead(s: Situation, build: Build, items: Items) -> Tip | None:
    """One of them is far ahead of the other four."""
    ranked = sorted(((items.worth(f.items), name) for f, name in zip(s.enemies, labels(s.enemies))), reverse=True)
    if len(ranked) < 3:
        return None
    (most, who), (second, _name) = ranked[:2]
    if most < 4000 or most < 1.3 * second or most - second < 1500 or build.behind and build.behind.champ["name"] == who:
        return None
    why = f"{who}'s items are worth {round(most, -2):,} gold, those of the next best enemy {round(second, -2):,}."
    physical = build.teams.mixes[who].physical
    if 0.35 < physical < 0.65:
        return Tip("ahead", IMPORTANT, f"{who} is far ahead: don't fight {who} alone.", who=who, why=why)
    stat, name = (2, "armor") if physical >= 0.65 else (3, "magic resist")
    step = _first_step(s, build, items, lambda i: i.stats[stat] >= 20 and not i.boots)
    if not step:
        return Tip("ahead", IMPORTANT, f"{who} is far ahead: {name} helps most.", who=who, why=why)
    part, item = step
    return Tip("ahead", IMPORTANT, f"{who} is far ahead: get {name} first.",
               f"{part.name} gives {part.stats[stat]:.0f} for {part.total:,} gold{_on_the_way(part, item)}.", part, who, why)


def _healing(s: Situation, build: Build, items: Items) -> Tip | None:
    t = build.teams
    if not t.healers:
        return None
    if cuts_healing(s.me.items, items) or t.we_have_wounds:
        return Tip("cut", INFO, f"{'You' if cuts_healing(s.me.items, items) else t.we_have_wounds} already cut"
                                f"{'' if cuts_healing(s.me.items, items) else 's'} the healing of {_list(t.healers)}.", who=t.healers[0])
    title = f"Nobody cuts the healing of {_list(t.healers)}."
    step = _first_step(s, build, items, lambda i: "wounds" in i.does)
    if not step:
        return Tip("healing", INFO, title, "Nothing in this build does it: ask a teammate.", who=t.healers[0])
    part, item = step
    return Tip("healing", IMPORTANT, title, f"{part.name} cuts it for {part.total:,} gold{_on_the_way(part, item)}.", part)


def _damage(build: Build) -> Tip | None:
    """Nearly all of them deal the same kind of damage: say what helps, of what's in this build."""
    kind, many = build.teams.mostly()
    if not kind:
        return None
    stat, name = (3, "magic resist") if kind == "AP" else (2, "armor")
    title = f"{many} of {len(build.teams.mixes)} enemies deal mostly {kind}"
    helps = [r for r in build.rows if r.item.stats[stat] >= 20]
    todo = [r.item for r in helps if not r.owned][:2]
    if todo:
        return Tip("damage", IMPORTANT, f"{title}: get {name}.", f"{_list([i.name for i in todo])} give{_s(todo)} it.", todo[0])
    if helps:
        return Tip("damage", INFO, f"{title}.", f"You already have {name} for that.", helps[0].item)
    return Tip("damage", INFO, f"{title}.", f"There's no {name} in this build: hardly anyone builds it on {build.champion}.")


def _against(s: Situation, build: Build, items: Items) -> Tip | None:
    """Three of them have bought protection from your damage, and you have nothing against that yet."""
    way = bought_way(s.me.items, items) or {"physical": "AD", "magic": "AP"}.get(damage(s.me.champ))
    if way not in ("AD", "AP"):
        return None
    stat, name, pen = (2, "armor", "armor_pen") if way == "AD" else (3, "magic resist", "magic_pen")
    many = len(_who(s, lambda f: sum(i.stats[stat] for c in f.items if (i := items.by_id.get(c))) >= PROTECTED))
    if many < 3 or any(pen in i.does for c in s.me.items if (i := items.by_id.get(c))):
        return None
    step = _first_step(s, build, items, lambda i: pen in i.does)
    if not step:
        return None
    part, item = step
    return Tip("against", IMPORTANT, f"{many} of them have bought {name}: get {part.name}.",
               f"It cuts through that for {part.total:,} gold{_on_the_way(part, item)}.", part)


def _boots(s: Situation, build: Build, items: Items) -> Tip | None:
    boots = next((r.item for r in build.rows if r.item.boots and not r.owned), None)
    if not boots or s.lane == Lane.ADC:  # (they may be in the quest slot, which the game doesn't show)
        return None
    if s.seconds < BOOTS_BY or MAGICAL_FOOTWEAR in s.my_runes or not s.my_runes or any(
            i.boots for c in s.me.items if (i := items.by_id.get(c))):
        return None
    simple = items.by_id.get(items.by_name.get("Boots", 0))
    return Tip("boots", IMPORTANT, f"{int(s.seconds // 60)} minutes in, and you have no boots yet.",
               f"Boots cost {simple.total} gold, and become {boots.name} later." if simple else "", simple or boots)


def _full(s: Situation, build: Build, items: Items) -> Tip | None:
    """No room for what you could buy. (If you have a part of the next item, that one makes room for it.)"""
    old = next((i for c in s.me.items if (i := items.by_id.get(c)) and i.name.startswith("Doran's")), None)
    if not (s.full and old and build.next and build.buy_now) or {p.id for p in _parts(build.next, items)} & {*s.me.items}:
        return None
    return Tip("full", USEFUL, f"Your inventory is full: sell {old.name}.",
               (f"You get {old.sell} gold back" if old.sell else "It makes room") + f" and can buy {build.buy_now[0].name}.", old)


def _elixir(s: Situation, build: Build, items: Items) -> Tip | None:
    if build.next or not build.rows or any(i.name.startswith("Elixir") for c in s.me.items if (i := items.by_id.get(c))):
        return None
    way = bought_way(s.me.items, items) or ("AP" if damage(s.me.champ) == "magic" else "AD")
    tanky = sum(r.item.tanky for r in build.rows)
    name = "Elixir of Iron" if is_tank(s.me.champ) and tanky >= 3 or tanky >= 4 else "Elixir of Sorcery" if way == "AP" else "Elixir of Wrath"
    elixir = items.by_id.get(items.by_name.get(name, 0))
    if not elixir or s.gold is None or s.gold < elixir.total:
        return None
    return Tip("elixir", USEFUL, "Your build is done: buy an elixir.", f"{name} costs {elixir.total} gold and lasts 3 minutes.", elixir)


def _guardian(s: Situation, build: Build, items: Items) -> Tip | None:
    """Everything's built and there's gold left: another item is worth more than a Guardian Angel that was just used.
    (The game doesn't show whether it was, so the tip leaves that to you.)"""
    angel, other = items.by_id.get(items.by_name.get("Guardian Angel", 0)), build.instead
    if not angel or not angel.sell or not other or s.gold is None:
        return None
    price = other.total - angel.sell
    if s.gold < price:
        return None
    return Tip("guardian", USEFUL, f"Guardian Angel used? Swap it for {other.name}.", f"Costs {price:,} gold. Swap back when it's ready again.", angel,
               why=f"After it saved you, it needs 5 minutes. Going back costs {angel.total - other.sell:,} gold more, as you get {other.sell:,} for {other.name}.")


def _hold(s: Situation, items: Items) -> Tip | None:
    """Only for those who'd buy it: carries and fighters with attack damage, which it builds into."""
    sash = items.by_id.get(items.by_name.get("Quicksilver Sash", 0))
    who = _who(s, lambda f: f.champ["id"] in HOLDERS)
    if (not who or not sash or s.seconds < HOLD_FROM or s.lane == Lane.SUP or s.me.champ["id"] in FREE_THEMSELVES or s.me.champ["tags"][:1] == ["Tank"]
            or (bought_way(s.me.items, items) or {"physical": "AD"}.get(damage(s.me.champ))) != "AD"
            or any("ends_stuns" in i.does for c in s.me.items if (i := items.by_id.get(c)))):
        return None
    return Tip("hold", USEFUL, f"{_list(who)} can hold you: Quicksilver Sash frees you.",
               f"For {sash.total:,} gold. Cleanse doesn't work against {'that ultimate' if len(who) == 1 else 'those ultimates'}.", sash)


# ---- what to do about them

def _stacks(s: Situation, items: Items) -> Tip | None:
    who, item = next(iter(_owners(s, items, ("Mejai's Soulstealer",))), ("", None))
    if not item or not all(item.at_risk):
        return None
    lost, each = item.at_risk
    return Tip("stacks", USEFUL, f"Go for {who}: dying costs up to {lost * each} ability power.",
               f"{item.name} loses up to {lost} stacks with every death.", item)


def _survive(s: Situation, items: Items) -> Tip | None:
    found = _owners(s, items, SAVES)
    who = list(dict.fromkeys(w for w, _i in found))
    return Tip("survive", USEFUL, f"{_list(who)} can survive a kill: save an ability.",
               _whose(found), found[0][1]) if found else None


def _shield(s: Situation, items: Items) -> Tip | None:
    found = _owners(s, items, SPELL_SHIELDS)
    who = list(dict.fromkeys(w for w, _i in found))
    return Tip("shield", USEFUL, f"{_list(who)} can block an ability: use a small one first.",
               _whose(found), found[0][1]) if found else None


def _camouflage(s: Situation, items: Items) -> Tip | None:
    ward, who = items.by_id.get(items.by_name.get("Control Ward", 0)), _who(s, lambda f: f.champ["id"] in CAMOUFLAGED)
    if not who or not ward or ward.id in s.me.items:
        return None
    return Tip("camouflage", USEFUL, f"Control wards reveal {_list(who)}.", f"They show camouflaged champions nearby, for {ward.total} gold.", ward)


def _invisible(s: Situation) -> Tip | None:
    who = _who(s, lambda f: f.champ["id"] in INVISIBLE)
    return Tip("invisible", INFO, f"Control wards don't reveal {_list(who)}.", "They only show camouflage, not real invisibility.",
               who=who[0]) if who else None


def _your_healing(s: Situation, items: Items) -> Tip | None:
    """You live off healing, and someone has bought something against it."""
    steals = any(i.tags & {"LifeSteal", "SpellVamp"} for i in items.finished(s.me.items))
    who = _who(s, lambda f: cuts_healing(f.items, items))
    if not who or not (s.me.champ["id"] in HEALERS or steals):
        return None
    return Tip("your_healing", USEFUL, f"Don't count on your healing against {_list(who)}.",
               f"{'An item' if len(who) == 1 else 'Items'} of theirs can cut it for a few seconds.", who=who[0])


def _team(s: Situation, build: Build) -> Tip | None:
    t = build.teams
    lack = [x for x in ("" if t.we_have_tank else "no tank besides you" if is_tank(s.me.champ) else "no tank",
                        f"hardly any {t.we_lack} damage" if t.we_lack else "") if x]
    return Tip("team", INFO, f"Your team has {' and '.join(lack)}.") if lack else None
