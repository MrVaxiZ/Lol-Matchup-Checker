"""The counter finder's ranking, report and Excel file."""

from openpyxl import load_workbook

from lol_matchup_checker import counters
from lol_matchup_checker.data import Lane
from lol_matchup_checker.models import Matchup


def test_rank_counters_orders_and_splits_low_sample():
    ms = [Matchup("A", "X", 500, 52.0), Matchup("B", "X", 50, 60.0), Matchup("C", "X", 900, 55.5),
          Matchup("D", "X", 300, 45.0)]
    reliable, thin = counters.rank_counters(ms, 100)
    assert [m.champ_playing for m in reliable] == ["C", "A", "D"]
    assert [m.champ_playing for m in thin] == ["B"]


def test_report_text():
    r = counters.CounterResult("Darius", Lane.TOP, [Matchup("Quinn", "Darius", 800, 54.2),
                                                    Matchup("Garen", "Darius", 900, 47.1),
                                                    Matchup("Vayne", "Darius", 40, 58.0)])
    text = counters.format_report(r, top=10, min_matches=100, patch_label="26.23")
    assert "Best counters vs Darius (top, patch 26.23)" in text
    assert text.index("Quinn") < text.index("Garen")
    assert "Don't pick into Darius: Garen (47.1%)" in text
    assert "Vayne (58.0%, 40 games)" in text


def test_counters_excel(tmp_path):
    r = counters.CounterResult("Kha'Zix", Lane.JG, [Matchup("Elise", "Kha'Zix", 800, 54.2),
                                                    Matchup("Rammus", "Kha'Zix", 20, 70.0)])
    out = counters.write_counters_excel(tmp_path / "c", [r], 100, "26.23")
    assert out.name == "c.xlsx"
    ws = load_workbook(out)["Kha'Zix jungle"]
    assert ws["A1"].value == "Counters vs Kha'Zix (jungle) - Patch 26.23"
    rows = [[c.value for c in row[:5]] for row in ws.iter_rows(min_row=4)]
    assert rows == [[1, "Elise", 54.2, 800, "A"], [None, "Rammus", 70.0, 20, "S+"]]
    assert ws["E4"].fill.start_color.rgb.endswith("008000")
