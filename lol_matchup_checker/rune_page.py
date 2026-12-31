"""Puts a rune page into the League client.

The app has one page of its own there, called "Peel <champion>", and only ever replaces that one. If all your
pages are in use, nothing is touched: it says which one it would have to replace, and you decide.
"""

from __future__ import annotations

from .lcu import Http

MARK = "Peel "  # how our own page is recognised
FORMER_MARK = "LMC "  # (what older versions called it)
PAGES = "/lol-perks/v1/pages"


class Full(Exception):
    """No room for another page. `page`: (id, name) of the one that would have to go."""

    def __init__(self, page: tuple[int, str] | None):
        super().__init__("all rune pages are in use")
        self.page = page


def put(http: Http, champion: str, trees: tuple[int, int], perks: list[int], replace: int | None = None) -> None:
    """Make this the current page. replace: the id of one of your own pages that may go (you were asked)."""
    pages = [p for p in http.get(PAGES) or [] if isinstance(p, dict) and p.get("isDeletable", True) and not p.get("isTemporary")]
    ours = [p for p in pages if str(p.get("name", "")).startswith((MARK, FORMER_MARK))]
    ours += [p for p in pages if p.get("id") == replace and p not in ours]
    if not ours and _full(http, len(pages)):
        raise Full(_least_missed(pages))
    for page in ours:
        http.ask("DELETE", f"{PAGES}/{page['id']}")
    status, made = http.ask("POST", PAGES, {"name": MARK + champion, "primaryStyleId": trees[0], "subStyleId": trees[1],
                                            "selectedPerkIds": perks, "current": True})
    if status >= 400:
        for page in ours:  # put back what had to go
            http.ask("POST", PAGES, {k: page[k] for k in ("name", "primaryStyleId", "subStyleId", "selectedPerkIds", "current") if k in page})
        if not ours and "max" in str(made).lower():
            raise Full(_least_missed(pages))
        raise OSError(f"League didn't take the rune page ({status})")
    if isinstance(made, dict) and made.get("isValid") is False:
        raise OSError("League says this rune page isn't complete")


def _full(http: Http, count: int) -> bool:
    room = http.get("/lol-perks/v1/inventory") or {}
    if "canAddCustomPage" in room:
        return not room["canAddCustomPage"]
    return "ownedPageCount" in room and count >= room["ownedPageCount"]


def _least_missed(pages: list[dict]) -> tuple[int, str] | None:
    """The one you haven't changed for the longest time, but not the one you're using."""
    others = [p for p in pages if not p.get("current")] or pages
    page = min(others, key=lambda p: p.get("lastModified") or 0, default=None)
    return (page["id"], str(page.get("name") or "")) if page else None
