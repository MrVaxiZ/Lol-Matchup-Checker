"""Advice for the running game: what to buy besides the next item, and what to watch out for.

Only things that are certain from what the game shows (who has bought what, your gold and runes) or from what a
champion can do. Nothing general, and nothing about the map or what an enemy could be doing.
"""

from __future__ import annotations

from dataclasses import dataclass

from .builds import HEALERS, Build, Item, Items, Situation, bought_way, labels
from .data import Lane
from .player import damage, is_tank

MAGICAL_FOOTWEAR = 8304  # you get boots later, and can't buy any before
BOOTS_BY = 600  # seconds
LOTS_OF_TRUE_DAMAGE = 0.2
SAVES = ("Guardian Angel", "Zhonya's Hourglass")
SPELL_SHIELDS = ("Banshee's Veil", "Edge of Night")


@dataclass(frozen=True)
class Tip:
    title: str
    more: str = ""  # left out if there's little room


def _list(names: list[str]) -> str:
    names = names[:2] + [f"{len(names) - 2} more"] if len(names) > 3 else names
    return ", ".join(names[:-1]) + (" and " if len(names) > 1 else "") + names[-1]


def to_buy(s: Situation, build: Build, items: Items) -> list[Tip]:
    """The most important first."""
    found = [_elixir(s, build, items), _mostly(build), _cut_healing(s, build, items), _boots(s, build, items)]
    return [t for t in found if t]


def to_watch(s: Situation, build: Build, items: Items) -> list[Tip]:
    """About the enemies."""
    found = [_strongest(s, build, items), _saves(s, items), _true_damage(build), _cuts_yours(s, items)]
    return [t for t in found if t]


# ---- what to buy

def _elixir(s: Situation, build: Build, items: Items) -> Tip | None:
    if build.next or not build.rows or any(i.name.startswith("Elixir") for c in s.me.items if (i := items.by_id.get(c))):
        return None
    way = bought_way(s.me.items, items) or ("AP" if damage(s.me.champ) == "magic" else "AD")
    tanky = sum(r.item.tanky for r in build.rows)
    name = "Elixir of Iron" if is_tank(s.me.champ) and tanky >= 3 or tanky >= 4 else "Elixir of Sorcery" if way == "AP" else "Elixir of Wrath"
    elixir = items.by_id.get(items.by_name.get(name, 0))
    if not elixir or s.gold is None or s.gold < elixir.total:
        return None
    return Tip("Your build is done: buy an elixir.", f"{name} costs {elixir.total} gold and lasts 3 minutes.")


def _parts(item: Item, items: Items) -> list[Item]:
    out = []
    for cid in item.parts:
        if part := items.by_id.get(cid):
            out += [part, *_parts(part, items)]
    return out


def cuts_healing(ids: list[int], items: Items) -> bool:
    return any("wounds" in i.does for c in ids if (i := items.by_id.get(c)))


def _cut_healing(s: Situation, build: Build, items: Items) -> Tip | None:
    t = build.teams
    if not t.healers or t.we_have_wounds or cuts_healing(s.me.items, items):
        return None
    for row in build.rows:
        if not row.owned and "wounds" in row.item.does:
            part = min((p for p in _parts(row.item, items) if "wounds" in p.does), key=lambda p: p.total, default=None)
            first = part or row.item
            return Tip(f"{_list(t.healers)} heal{'s' if len(t.healers) == 1 else ''}, and nobody on your team cuts it.",
                       f"{first.name} already cuts it for {first.total:,} gold" + (f", on the way to {row.item.name}." if part else "."))
    return None


def _mostly(build: Build) -> Tip | None:
    """Nearly all of them deal the same kind of damage: say what helps, of what's in this build."""
    kind, many = build.teams.mostly()
    if not kind:
        return None
    stat, name = (3, "magic resist") if kind == "AP" else (2, "armor")
    helps = [r for r in build.rows if r.item.stats[stat] >= 20]
    todo = [r.item.name for r in helps if not r.owned][:2]
    more = (f"{_list(todo)} give{'s' if len(todo) == 1 else ''} you that." if todo else f"You already have {name} for that." if helps else
            f"There's no {name} in this build: hardly anyone builds it on {build.champion}.")
    return Tip(f"{many} of {len(build.teams.mixes)} enemies deal mostly {kind}{f': get {name}' if todo else ''}.", more)


def _boots(s: Situation, build: Build, items: Items) -> Tip | None:
    boots = next((r.item for r in build.rows if r.item.boots and not r.owned), None)
    if not boots or s.lane == Lane.ADC:  # (they may be in the quest slot, which the game doesn't show)
        return None
    if s.seconds < BOOTS_BY or MAGICAL_FOOTWEAR in s.my_runes or not s.my_runes or any(
            i.boots for c in s.me.items if (i := items.by_id.get(c))):
        return None
    simple = items.by_id.get(items.by_name.get("Boots", 0))
    return Tip(f"{int(s.seconds // 60)} minutes in, and you have no boots yet.",
               f"Boots cost {simple.total} gold, and become {boots.name} later." if simple else "")


# ---- what to watch out for

def _strongest(s: Situation, build: Build, items: Items) -> Tip | None:
    """One of them is far ahead of the other four."""
    ranked = sorted(((items.worth(f.items), name) for f, name in zip(s.enemies, labels(s.enemies))), reverse=True)
    if len(ranked) < 3:
        return None
    (most, who), (second, _who) = ranked[:2]
    if most < 4000 or most < 1.3 * second or most - second < 1500 or build.behind and build.behind.champ["name"] == who:
        return None
    mix = build.teams.mixes[who]
    helps = "armor" if mix.physical >= 0.65 else "magic resist" if mix.physical <= 0.35 else ""
    return Tip(f"{who} is far ahead: items worth {round(most, -2):,} gold, the next one has {round(second, -2):,}." +
               (f" {helps.capitalize()} helps most." if helps else ""))


def _saves(s: Situation, items: Items) -> Tip | None:
    def owners(names: tuple[str, ...]) -> list[str]:
        wanted = {items.by_name.get(n): n for n in names}
        return [f"{who} ({wanted[c]})" for f, who in zip(s.enemies, labels(s.enemies)) for c in dict.fromkeys(f.items) if c in wanted]
    survive, block = owners(SAVES), owners(SPELL_SHIELDS)
    said = ([f"Can survive a kill: {_list(survive)}."] if survive else []) + ([f"Blocks an ability: {_list(block)}."] if block else [])
    return Tip(" ".join(said)) if said else None


def _true_damage(build: Build) -> Tip | None:
    who = [name for name, m in build.teams.mixes.items() if m.source == "games" and m.td >= LOTS_OF_TRUE_DAMAGE]
    if not who:
        return None
    return Tip(f"{_list(who)} deal{'s' if len(who) == 1 else ''} a lot of true damage: armor and magic resist don't help.")


def _cuts_yours(s: Situation, items: Items) -> Tip | None:
    """You live off healing, and someone has bought something against it."""
    steals = any(i.tags & {"LifeSteal", "SpellVamp"} for i in items.finished(s.me.items))
    who = [name for f, name in zip(s.enemies, labels(s.enemies)) if cuts_healing(f.items, items)]
    if not who or not (s.me.champ["id"] in HEALERS or steals):
        return None
    return Tip(f"{_list(who)} can cut your healing.")
