"""Static data: lanes, champion aliases, patch names; and where the app keeps its files."""

from __future__ import annotations

import os
import re
from enum import Enum
from pathlib import Path


class Lane(str, Enum):
    TOP = "top"
    JG = "jungle"
    MID = "mid"
    ADC = "adc"
    SUP = "support"


LANE_INPUTS: dict[str, Lane] = {
    "top": Lane.TOP,
    "jg": Lane.JG,
    "jng": Lane.JG,
    "jungle": Lane.JG,
    "mid": Lane.MID,
    "middle": Lane.MID,
    "adc": Lane.ADC,
    "bot": Lane.ADC,
    "sup": Lane.SUP,
    "supp": Lane.SUP,
    "support": Lane.SUP,
}

CHAMP_ALIASES: dict[str, str] = {
    "lb": "LeBlanc",
    "vlad": "Vladimir",
    "kata": "Katarina",
    "morde": "Mordekaiser",
    "yas": "Yasuo",
    "cho": "Cho'Gath",
    "cas": "Cassiopeia",
    "cait": "Caitlyn",
    "mundo": "Dr. Mundo",
    "fiddle": "Fiddlesticks",
    "gp": "Gangplank",
    "heca": "Hecarim",
    "jarvan": "Jarvan IV",
    "j4": "Jarvan IV",
    "kaisa": "Kai'Sa",
    "robal": "Kha'Zix",
    "robak": "Kha'Zix",
    "kog": "Kog'Maw",
    "miss": "Miss Fortune",
    "mf": "Miss Fortune",
    "yi": "Master Yi",
    "morg": "Morgana",
    "noc": "Nocturne",
    "nunu": "Nunu & Willump",
    "panth": "Pantheon",
    "rene": "Renekton",
    "reksai": "Rek'Sai",
    "gazownik": "Singed",
    "tahm": "Tahm Kench",
    "trynda": "Tryndamere",
    "tf": "Twisted Fate",
    "velkoz": "Vel'Koz",
    "ww": "Warwick",
    "xin": "Xin Zhao",
    "lee": "Lee Sin",
    "asol": "Aurelion Sol",
    "ksante": "K'Sante",
    "renata": "Renata Glasc",
    "belveth": "Bel'Veth",
}

# Short names (as in u.gg's addresses) that are not simply "lowercase name with non-letters removed".
_SPECIAL_SLUGS: dict[str, str] = {
    "Nunu & Willump": "nunu",
    "Renata Glasc": "renata",
}


_PATCH_RE = re.compile(r"^\s*(\d{1,2})\s*[._,-]\s*(\d{1,2})\s*$")


# Riot renamed patches by year in 2025: what the game and u.gg's pages call "26.21" is
# internally patch 16.21, and u.gg's URLs and data use the internal number (patch=16_21).
_YEAR_NAMING_OFFSET = 10


def _split_patch(text: str) -> tuple[int, int]:
    match = _PATCH_RE.match(text or "")
    if not match:
        raise ValueError(f"'{text}' is not a patch number, expected something like 26.18")
    return int(match.group(1)), int(match.group(2))


def patch_display(text: str) -> str:
    """Patch as players see it: '16_21' / '16.21' / '26.21' -> '26.21'."""
    major, minor = _split_patch(text)
    if 15 <= major < 15 + _YEAR_NAMING_OFFSET:
        major += _YEAR_NAMING_OFFSET
    return f"{major}.{minor}"


def patch_internal(text: str) -> str:
    """Patch as u.gg's URLs want it: '26.21' / '16.21' -> '16_21'."""
    major, minor = _split_patch(patch_display(text))
    if major >= 15 + _YEAR_NAMING_OFFSET:
        major -= _YEAR_NAMING_OFFSET
    return f"{major}_{minor}"


def normalize_patch(text: str) -> str:
    """'26.18', '26_18', '26-18', '16.18' -> '26.18'. Raises ValueError for anything else."""
    return patch_display(text)


def champion_slug(name: str) -> str:
    """'Kha'Zix' -> 'khazix', 'Dr. Mundo' -> 'drmundo', 'Nunu & Willump' -> 'nunu'."""
    if name in _SPECIAL_SLUGS:
        return _SPECIAL_SLUGS[name]
    return re.sub(r"[^a-z0-9]", "", name.lower())


def app_data_dir() -> Path:
    """%LOCALAPPDATA%\\lol-matchup-checker on Windows, ~/.cache/lol-matchup-checker elsewhere."""
    path = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".cache")) / "lol-matchup-checker"
    path.mkdir(parents=True, exist_ok=True)
    return path
