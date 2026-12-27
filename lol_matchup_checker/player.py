"""What the League client knows about you: your rank and your own recent results.

Both come from the client's local API (see lcu.py), which Riot doesn't document. So everything here
expects missing or changed fields and then simply returns nothing: the app works without it.
"""

from __future__ import annotations

from .ugg_data import EMERALD_PLUS

RANK_PATH = "/lol-ranked/v1/current-ranked-stats"
HISTORY_PATH = "/lol-match-history/v1/products/lol/current-summoner/matches?begIndex={}&endIndex={}"
REGION_PATH = "/riotclient/region-locale"
HISTORY_GAMES = 100
REMAKE_SECONDS = 300
# normal and ranked games on Summoner's Rift; ARAM, Arena etc. say little about lane matchups
RIFT_QUEUES = {400, 420, 430, 440, 480, 490, 700}

# Your tier -> u.gg's rank group. From Emerald up there are few players, so "and above" gives usable numbers.
TIER_TO_RANK = {"IRON": "12", "BRONZE": "7", "SILVER": "6", "GOLD": "5", "PLATINUM": "4", "EMERALD": EMERALD_PLUS,
                "DIAMOND": "11", "MASTER": "14", "GRANDMASTER": "14", "CHALLENGER": "14"}


def rank_from_stats(stats) -> str | None:
    """The u.gg rank id for your solo queue tier, else your flex tier; None if unranked or unreadable."""
    if not isinstance(stats, dict):
        return None
    queues = {}
    if isinstance(stats.get("queueMap"), dict):
        queues.update(stats["queueMap"])
    for q in stats.get("queues") or []:
        if isinstance(q, dict):
            queues.setdefault(q.get("queueType"), q)
    for name in ("RANKED_SOLO_5x5", "RANKED_FLEX_SR"):
        tier = str((queues.get(name) or {}).get("tier") or "").upper()
        if tier in TIER_TO_RANK:
            return TIER_TO_RANK[tier]
    return None


def games_from_history(page) -> list[dict]:
    """The games in one page of the match history (newest first)."""
    games = page.get("games") if isinstance(page, dict) else None
    if isinstance(games, dict):
        games = games.get("games")
    return [g for g in games if isinstance(g, dict)] if isinstance(games, list) else []


def record_by_champion(games: list[dict]) -> dict[int, tuple[int, int]]:
    """{champion id: (wins, losses)} from your own games on Summoner's Rift, without remakes."""
    out: dict[int, tuple[int, int]] = {}
    for g in games:
        try:
            if int(g.get("queueId") or 0) not in RIFT_QUEUES or int(g.get("gameDuration") or 0) < REMAKE_SECONDS:
                continue
            players = g.get("participants") or []
            if len(players) != 1:  # the list normally has only you; a full game would need finding you in it
                continue
            stats = players[0].get("stats") or {}
            if "win" not in stats:
                continue
            cid, won = int(players[0]["championId"]), stats["win"] in (True, "Win", "true")
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
        wins, losses = out.get(cid, (0, 0))
        out[cid] = (wins + won, losses + (not won))
    return out


def load(http) -> tuple[str | None, dict[int, tuple[int, int]]]:
    """(rank id or None, your record per champion), read with an lcu.Http connection."""
    rank, games, seen = None, [], set()
    try:
        rank = rank_from_stats(http.get(RANK_PATH))
    except (OSError, ValueError):
        pass
    try:
        while len(games) < HISTORY_GAMES:  # the client may hand out fewer games at a time than asked for
            page = games_from_history(http.get(HISTORY_PATH.format(len(games), HISTORY_GAMES - 1)))
            new = [g for g in page if g.get("gameId") not in seen]
            if not new:
                break
            seen |= {g.get("gameId") for g in new}
            games += new
    except (OSError, ValueError):
        pass
    return rank, record_by_champion(games)


# ------------------------------------------------------------------ team composition

def team_gaps(others: list[dict], pool: list[dict]) -> list[tuple[str, list[str]]]:
    """What your team still lacks, and who in your pool would add it: [("no magic damage", ["Elise"])].

    `others`: your teammates' champions so far, `pool`: yours that can still be picked. Uses Riot's own champion
    tags and ratings. Says nothing before three teammates are known: too early to call it a gap."""
    if len(others) < 3:
        return []
    kinds = [damage(c) for c in others]
    dealers = [k for c, k in zip(others, kinds) if not is_support(c)]
    gaps = []
    for kind, other in (("magic", "physical"), ("physical", "magic")):
        if dealers.count(other) >= 2 and not {kind, "mixed", "unknown"} & set(dealers):
            gaps.append((f"hardly any {kind} damage", [c["name"] for c in pool if damage(c) in (kind, "mixed")]))
    if not any(is_tank(c) for c in others):
        gaps.append(("no tank", [c["name"] for c in pool if is_tank(c)]))
    return gaps


# Riot's ratings are missing or misleading for these (e.g. Gwen counts as physical, Bel'Veth as magic)
REAL_DAMAGE = {**dict.fromkeys(("Akshan", "Bel'Veth", "Gnar", "K'Sante", "Nasus", "Qiyana"), "physical"),
               **dict.fromkeys(("Diana", "Elise", "Fizz", "Gwen", "Hwei", "Kayle", "Kennen", "Seraphine", "Twisted Fate", "Vex"), "magic"),
               **dict.fromkeys(("Shyvana", "Udyr", "Jax", "Volibear", "Warwick", "Corki", "Kai'Sa", "Kog'Maw", "Ornn"),
                               "mixed")}


def damage(champ: dict) -> str:
    """"magic", "physical", "mixed" or "unknown", from Riot's 0-10 ratings."""
    if champ["name"] in REAL_DAMAGE:
        return REAL_DAMAGE[champ["name"]]
    attack, magic = champ.get("attack", 0), champ.get("magic", 0)
    if not attack and not magic:  # some new champions aren't rated yet
        return "unknown"
    if abs(attack - magic) >= 2:
        return "magic" if magic > attack else "physical"
    return "physical" if "Marksman" in champ["tags"] else "mixed"


def is_support(champ: dict) -> bool:
    return champ["tags"][:1] == ["Support"]


def is_tank(champ: dict) -> bool:
    return "Tank" in champ["tags"]
