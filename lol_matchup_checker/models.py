"""Matchup model, rating thresholds and champion-name resolution."""

from __future__ import annotations

from dataclasses import dataclass, field

from .data import CHAMP_ALIASES, champion_slug


RATING_ORDER = ("D", "C", "B", "A", "S", "S+")  # worst to best, like League's grades
NA = "N/A"

# rating -> (fill colour, font colour), used by both the window and the Excel sheets
RATING_STYLES: dict[str, tuple[str, str]] = {
    "D": ("F0004D", "000000"),   # RedNcs     under 49%
    "C": ("FFFF00", "000000"),   # Yellow     49-51%
    "B": ("ADFF2F", "000000"),   # GreenYellow 51-53%
    "A": ("008000", "FFFFFF"),   # Green      53-55%
    "S": ("0000FF", "FFFFFF"),   # Blue       55-60%
    "S+": ("800080", "FFFFFF"),  # Purple     60%+
    NA: ("000000", "FFFFFF"),    # Black
}


def rate(win_rate: float) -> str:
    """Your win rate in the matchup as a League-style grade (see README legend)."""
    if win_rate < 49.0:
        return "D"
    if win_rate <= 51.0:
        return "C"
    if win_rate < 53.0:
        return "B"
    if win_rate < 55.0:
        return "A"
    if win_rate < 60.0:
        return "S"
    return "S+"


@dataclass
class Matchup:
    champ_playing: str
    champ_against: str
    matches: int
    win_rate: float  # win rate of champ_playing vs champ_against, in percent
    rating: str = field(init=False)

    def __post_init__(self) -> None:
        self.rating = rate(self.win_rate)


def resolve_champions(user_input: list[str], names: list[str]) -> tuple[list[str], list[str]]:
    """Map what the user typed (aliases, any casing, with or without spaces/apostrophes)
    to the champions' exact names.

    Returns (resolved, unrecognized). Duplicates are dropped, order is kept.
    """
    by_slug = {champion_slug(name): name for name in names}
    resolved: list[str] = []
    unrecognized: list[str] = []

    for raw in user_input:
        text = raw.strip()
        candidate = CHAMP_ALIASES.get(text.lower(), text)
        name = by_slug.get(champion_slug(candidate))
        if name is None:
            unrecognized.append(raw)
        elif name not in resolved:
            resolved.append(name)

    return resolved, unrecognized
