"""Putting a rune page into the League client: only our own page is ever replaced, unless you say so."""

import pytest
from fake_builds import RUNES_RAW
from fake_league_client import FakeLeagueClient, rune_page

from lol_matchup_checker import lcu, rune_page as pages
from lol_matchup_checker.runes import SHARD_ROWS, SHARDS, Runes, full_shards

PERKS = [8010, 9111, 9104, 8299, 8444, 8451, 5008, 5008, 5001]


@pytest.fixture
def client(tmp_path):
    client = FakeLeagueClient().start()
    client.http = lcu.Http(lcu.parse_lockfile(client.write_lockfile(tmp_path).read_text()))
    yield client
    client.http.close()
    client.stop()


def names(client):
    return [p["name"] for p in client.pages]


def test_new_page(client):
    client.pages = [rune_page(50, "Preset", deletable=False), rune_page(1, "Mine", current=True)]
    pages.put(client.http, "Darius", (8000, 8400), PERKS)
    assert names(client) == ["Preset", "Mine", "Peel Darius"]
    made = client.pages[-1]
    assert (made["primaryStyleId"], made["subStyleId"], made["selectedPerkIds"], made["current"]) == (8000, 8400, PERKS, True)
    pages.put(client.http, "Garen", (8000, 8400), PERKS)  # takes the place of our own one, though all are in use now
    assert names(client) == ["Preset", "Mine", "Peel Garen"]


def test_a_page_with_the_former_name_is_ours_too(client):
    client.pages = [rune_page(1, "LMC Darius"), rune_page(2, "Mine", current=True)]
    pages.put(client.http, "Garen", (8000, 8400), PERKS)
    assert names(client) == ["Mine", "Peel Garen"]


def test_no_room_asks_first(client):
    client.pages = [rune_page(1, "Old", modified=5), rune_page(2, "Now", current=True, modified=1)]
    with pytest.raises(pages.Full) as e:
        pages.put(client.http, "Darius", (8000, 8400), PERKS)
    assert e.value.page == (1, "Old") and not client.writes  # not the one in use, and nothing was touched
    pages.put(client.http, "Darius", (8000, 8400), PERKS, replace=1)
    assert names(client) == ["Now", "Peel Darius"]


def test_refused_page_brings_yours_back(client):
    client.pages = [{**rune_page(1, "Old"), "selectedPerkIds": PERKS}, rune_page(2, "Now", current=True)]
    client.refuse_pages = True
    with pytest.raises(OSError):
        pages.put(client.http, "Darius", (8000, 8400), PERKS, replace=1)
    assert sorted(names(client)) == ["Now", "Old"]
    assert next(p for p in client.pages if p["name"] == "Old")["selectedPerkIds"] == PERKS


def test_a_post_isnt_sent_twice(client):
    client.http.get(pages.PAGES)
    client.http.conn.sock.close()  # the connection is gone when it's needed
    with pytest.raises(OSError):
        client.http.ask("POST", pages.PAGES, {"name": "x"})
    assert not client.writes


def test_shards_are_always_complete():
    assert full_shards([]) == [5008, 5008, 5001]
    assert full_shards([], [5005, 5010, 5011]) == [5005, 5010, 5011]
    assert full_shards([5007, 5002, 5013], [5005, 5010, 5011]) == [5007, 5010, 5013]  # armor doesn't exist any more
    assert all(SHARDS[r.id] for row in SHARD_ROWS for r in row)
    assert set(Runes(RUNES_RAW).tree_icons) == set(Runes(RUNES_RAW).trees)
