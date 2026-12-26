"""Counter finder: give it a champion, get the champions that beat it, from u.gg.

The target's own u.gg data file (see ugg_data.py) has every opponent's results against it, so one
download answers it. The opponents with the highest win rate are the counters.

    lol-counters darius
    lol-counters vlad --lane mid --top 15
    python -m lol_matchup_checker.counters j4 elise --lane jg
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .cli import add_data_options, rank_id, run_cli
from .data import LANE_INPUTS, Lane
from .models import Matchup, resolve_champions
from .ugg_data import UggData, best_lane


# ------------------------------------------------------------------ pure helpers

@dataclass
class CounterResult:
    target: str
    lane: Lane
    matchups: list[Matchup]  # champ_playing = candidate, win_rate = candidate's WR vs target


def rank_counters(matchups: list[Matchup], min_matches: int) -> tuple[list[Matchup], list[Matchup]]:
    """(counters with enough games, best first; low-sample ones, best first)."""
    ordered = sorted(matchups, key=lambda m: (-m.win_rate, -m.matches))
    reliable = [m for m in ordered if m.matches >= min_matches]
    thin = [m for m in ordered if m.matches < min_matches]
    return reliable, thin


def format_report(result: CounterResult, top: int, min_matches: int, patch_label: str) -> str:
    reliable, thin = rank_counters(result.matchups, min_matches)
    lines = ["", f"=== Best counters vs {result.target} ({result.lane.value}, patch {patch_label}) ==="]
    if not reliable:
        lines.append(f"No matchups with at least {min_matches} games. Try --min-matches lower.")
    else:
        lines.append(f"{'#':>3}  {'Champion':<16}{'Win rate':>9}{'Matches':>10}  Rating")
        for i, m in enumerate(reliable[:top], start=1):
            lines.append(f"{i:>3}  {m.champ_playing:<16}{m.win_rate:>8.2f}%{m.matches:>10,}  {m.rating}")
        worst = [m for m in reversed(reliable) if m.win_rate < 50.0][:5]
        if worst:
            lines.append(f"Don't pick into {result.target}: "
                         + ", ".join(f"{m.champ_playing} ({m.win_rate:.1f}%)" for m in worst))
    thin_good = [m for m in thin if m.win_rate >= 51.0][:5]
    if thin_good:
        lines.append(f"Promising but under {min_matches} games: "
                     + ", ".join(f"{m.champ_playing} ({m.win_rate:.1f}%, {m.matches} games)" for m in thin_good))
    return "\n".join(lines)


def write_counters_excel(path: str | Path, results: list[CounterResult], min_matches: int,
                         patch_label: str | None = None) -> Path:
    """One sheet per target champion, counters sorted best first, colour-coded like Matchups.xlsx."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    from .excel import RATING_STYLES, _autofit

    path = Path(path)
    if path.suffix.lower() != ".xlsx":
        path = path.with_name(path.name + ".xlsx")

    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    for result in results:
        title = f"{result.target} {result.lane.value}"
        for ch in "[]:*?/\\":
            title = title.replace(ch, "")
        title = title[:31]
        n = 2
        while title in used:
            title = f"{title[:28]} {n}"
            n += 1
        used.add(title)
        ws = wb.create_sheet(title)

        ws.append([f"Counters vs {result.target} ({result.lane.value})"
                   + (f" - Patch {patch_label}" if patch_label else "")])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append([f"Win rate = the counter's win rate against {result.target}. "
                   f"Grey rows have fewer than {min_matches} games."])
        ws["A2"].font = Font(italic=True, color="666666")
        ws.append(["#", "Counter", "Win Rate %", "Matches", "Rating"])
        for cell in ws[3]:
            cell.font = Font(bold=True)

        reliable, thin = rank_counters(result.matchups, min_matches)
        for i, m in enumerate(reliable, start=1):
            ws.append([i, m.champ_playing, m.win_rate, m.matches, m.rating])
            fill, font = RATING_STYLES[m.rating]
            cell = ws.cell(row=ws.max_row, column=5)
            cell.fill = PatternFill("solid", start_color=fill, end_color=fill)
            cell.font = Font(color=font, bold=True)
        for m in thin:
            ws.append(["", m.champ_playing, m.win_rate, m.matches, m.rating])
            for cell in ws[ws.max_row]:
                cell.font = Font(color="999999", italic=True)

        ws.auto_filter.ref = f"A3:E{max(ws.max_row, 3)}"
        ws.freeze_panes = "A4"
        _autofit(ws)
        ws.column_dimensions["A"].width = 5  # the long title in A1 shouldn't widen the rank column

    wb.save(path)
    return path.resolve()


# ----------------------------------------------------------------------- CLI

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lol-counters",
        description="Finds the champions that counter the given champion(s), using u.gg matchup data.",
        epilog="Example: lol-counters darius   |   lol-counters vlad --lane mid --top 15",
    )
    p.add_argument("champs", nargs="+", metavar="CHAMP", help="Champion(s) to find counters for (names or aliases).")
    p.add_argument("--lane", "--role", type=str.lower, choices=sorted(LANE_INPUTS), metavar="LANE", default=None,
                   help="top, jg, mid, adc or sup. Default: the role the champion is played in most.")
    p.add_argument("--top", type=int, default=10, help="How many counters to print (default: 10). Excel has all.")
    p.add_argument("--min-matches", type=int, default=100,
                   help="Matchups with fewer games are listed separately as low-sample (default: 100).")
    p.add_argument("--out", default="Counters.xlsx", help="Excel output path (default: Counters.xlsx).")
    p.add_argument("--no-excel", action="store_true", help="Only print the results, don't write Excel.")
    add_data_options(p)
    return p


def run(args: argparse.Namespace, collect: dict | None = None, *, champions: dict[int, str] | None = None,
        stop: threading.Event | None = None) -> int:
    """`collect`, if given, receives the results (used by the window). `champions`: {id: name}, if already
    known. Raises DataUnavailable, or Stopped once `stop` is set."""
    started = time.monotonic()
    forced_lane = LANE_INPUTS[args.lane] if args.lane else None
    min_pick, min_matches = max(0.0, args.min_pick_rate), max(0, args.min_matches)
    data = UggData(args.patch, champions, rank=rank_id(args.rank), stop=stop)
    print("Reading u.gg's data...")
    data.load()
    targets, unknown = resolve_champions(args.champs, data.champion_names)
    for raw in unknown:
        print(f"'{raw}': not a champion name (typo?). Skipping.")

    count = 0

    def downloaded(name: str) -> None:
        nonlocal count
        count += 1
        print(f"[{count}/{len(targets)}] Downloaded {name}'s matchups")

    files = data.matchups(targets, downloaded)
    if files:
        print(f"u.gg is showing data for patch {data.patch_label}, {data.rank_label}.")
    results: list[CounterResult] = []
    for target, file in zip(targets, files):
        print()
        games = {lane: g for lane, g in file.games_by_lane().items() if g > 0}
        if forced_lane:
            lane = forced_lane
        elif not games:
            print(f"u.gg has no games for {target} on this patch. Skipping.")
            continue
        else:
            lane, games = best_lane(file)
            total = sum(games.values())
            others = ", ".join(f"{l.value} {100.0 * g / total:.0f}%"
                               for l, g in sorted(games.items(), key=lambda kv: -kv[1]) if l != lane)
            print(f"{target} is played {lane.value} in {100.0 * games[lane] / total:.0f}% of games"
                  + (f" (also: {others})" if others else "") + f". Finding {lane.value} counters "
                  "(use --lane for another role).")
        lane_games = games.get(lane, 0)
        if lane_games == 0:
            print(f"u.gg has no {lane.value} games for {target} on this patch. Skipping.")
            continue
        if lane_games < 1000:
            print(f"Note: {target} has only {lane_games:,} {lane.value} games, results may be noisy.")

        opponents = [o for o in file.opponents(lane) if o.name != target and o.pick_rate >= min_pick]
        matchups = [file.opponent_win_rate(lane, o.name) for o in opponents]
        for m in matchups:
            print(f"{m.champ_playing} vs {target} : [{m.win_rate}%] WR, [{m.matches}] Matches")
        result = CounterResult(target, lane, matchups)
        results.append(result)
        print(format_report(result, max(1, args.top), min_matches, data.patch_label))

    if not results:
        print("Nothing found.")
        return 1
    path = None
    if not args.no_excel:
        path = write_counters_excel(args.out, results, min_matches, data.patch_label)
        print(f"\nExcel saved to : \n'{path}'")
    if collect is not None:
        collect.update(results=results, patch=data.patch_label, rank=data.rank_label, min_matches=min_matches, excel=path)
    print(f"Finished in {time.monotonic() - started:.1f} s")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return run_cli(lambda: run(args))


if __name__ == "__main__":
    sys.exit(main())
