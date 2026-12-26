"""Names, patches, ratings and the Excel sheet."""

import pytest
from openpyxl import load_workbook

from lol_matchup_checker.data import champion_slug
from lol_matchup_checker.excel import write_excel
from lol_matchup_checker.models import Matchup, rate, resolve_champions

@pytest.mark.parametrize(
    "name,slug",
    [
        ("Kha'Zix", "khazix"),
        ("Dr. Mundo", "drmundo"),
        ("Nunu & Willump", "nunu"),
        ("Renata Glasc", "renata"),
        ("Jarvan IV", "jarvaniv"),
        ("Master Yi", "masteryi"),
        ("Darius", "darius"),
    ],
)
def test_slug(name, slug):
    assert champion_slug(name) == slug


@pytest.mark.parametrize(
    "wr,rating",
    [(48.99, "D"), (49.0, "C"), (51.0, "C"), (51.01, "B"), (53.0, "A"), (55.0, "S"), (59.99, "S"), (60.0, "S+")],
)
def test_rating_thresholds(wr, rating):
    assert rate(wr) == rating


def test_resolve_champions():
    lane = ["Darius", "Garen", "K'Sante", "Dr. Mundo", "Vladimir"]
    resolved, unknown = resolve_champions(["vlad", "DARIUS", "ksante", "mundo", "k'sante", "Teemo"], lane)
    assert resolved == ["Vladimir", "Darius", "K'Sante", "Dr. Mundo"]
    assert unknown == ["Teemo"]


def test_excel_layout(tmp_path):
    lane = ["Garen", "Darius", "Vladimir"]
    mine = ["Darius", "Vladimir"]
    matchups = [
        Matchup("Darius", "Garen", 1000, 51.63),
        Matchup("Darius", "Vladimir", 800, 47.0),
        Matchup("Vladimir", "Garen", 500, 61.2),
    ]
    out = write_excel(tmp_path / "out", mine, lane, matchups)
    assert out.name == "out.xlsx"

    ws = load_workbook(out)["Matchups"]
    assert [c.value for c in ws[1]] == [None, "MyChamp#1", "MyChamp#2"]
    assert [c.value for c in ws[2]] == ["Champion Against", "Darius", "Vladimir"]
    rows = [[c.value for c in r] for r in ws.iter_rows(min_row=3)]
    assert rows == [
        ["Darius", "N/A", "N/A"],  # Vladimir vs Darius has no games -> N/A, Darius vs Darius -> N/A
        ["Garen", "B", "S+"],
        ["Vladimir", "D", "N/A"],
    ]
    assert ws["B4"].fill.start_color.rgb.endswith("ADFF2F")

    raw = load_workbook(out)["Raw Data"]
    assert raw.max_row == 4


@pytest.mark.parametrize("text,expected", [("26.18", "26.18"), ("26_18", "26.18"), ("26-8", "26.8"), (" 26.08 ", "26.8")])
def test_normalize_patch(text, expected):
    from lol_matchup_checker.data import normalize_patch
    assert normalize_patch(text) == expected


@pytest.mark.parametrize("bad", ["latest", "26", "26.18.1", ""])
def test_normalize_patch_rejects(bad):
    from lol_matchup_checker.data import normalize_patch
    with pytest.raises(ValueError):
        normalize_patch(bad)


def test_excel_patch_label(tmp_path):
    out = write_excel(tmp_path / "p.xlsx", ["Darius"], ["Garen"], [Matchup("Darius", "Garen", 10, 52.0)], patch_label="26.18")
    assert load_workbook(out)["Matchups"]["A1"].value == "Patch 26.18"


@pytest.mark.parametrize("text,display,internal", [
    ("26.21", "26.21", "16_21"), ("16_21", "26.21", "16_21"), ("16.9", "26.9", "16_9"),
    ("25.24", "25.24", "15_24"), ("14.20", "14.20", "14_20"),
])
def test_patch_naming(text, display, internal):
    from lol_matchup_checker.data import patch_display, patch_internal
    assert patch_display(text) == display
    assert patch_internal(text) == internal
