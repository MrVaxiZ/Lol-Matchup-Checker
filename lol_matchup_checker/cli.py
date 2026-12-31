"""Command line interface: `gen` (matchup sheet) and `alias`."""

from __future__ import annotations

import argparse
import sys
import threading
import time

from .data import CHAMP_ALIASES, LANE_INPUTS, normalize_patch
from .excel import write_excel
from .models import resolve_champions
from .ugg_data import EMERALD_PLUS, RANKS, DataUnavailable, UggData, lane_opponents, matchup_sheet


def patch_arg(text: str) -> str:
    try:
        return normalize_patch(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def add_data_options(p: argparse.ArgumentParser) -> None:
    """Options shared by `gen` and the counter finder."""
    p.add_argument("--patch", type=patch_arg, default=None, metavar="PATCH",
                   help="Patch to pull data for, e.g. 26.18 (default: latest).")
    p.add_argument("--rank", choices=[url for _id, url, _label in RANKS], default="emerald_plus", metavar="RANK",
                   help="Whose games to count: " + ", ".join(url for _id, url, _label in RANKS) + " (default: emerald_plus).")
    p.add_argument("--min-pick-rate", type=float, default=0.5, metavar="PERCENT",
                   help="Only include opponents picked in at least this %% of the lane's games "
                        "(default: 0.5, same as u.gg's tier list). 0 = every champion u.gg has games for.")


def rank_id(url_name: str) -> str:
    return next((rank for rank, url, _label in RANKS if url == url_name), EMERALD_PLUS)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lol-matchup",
        description="Peel on the command line - puts matchup win rates from u.gg into an Excel sheet.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser(
        "gen",
        help="Generate the Excel file with matchups.",
        description="Example: lol-matchup gen --lane mid --champs vlad lb",
    )
    gen.add_argument("--lane", "--role", required=True, type=str.lower, choices=sorted(LANE_INPUTS),
                     metavar="LANE", help="top, jg (jungle), mid, adc (bot) or sup (support)")
    gen.add_argument("--champs", required=True, nargs="+", metavar="CHAMP",
                     help="Champions you play (names or aliases, see `alias`).")
    gen.add_argument("--out", default="Matchups.xlsx", help="Output Excel path (default: Matchups.xlsx).")
    add_data_options(gen)

    sub.add_parser("alias", help="List all champion aliases.")
    return parser


def cmd_alias() -> int:
    for alias, champ in CHAMP_ALIASES.items():
        print(f"Alias : '{alias}', Champion : '{champ}'")
    return 0


def cmd_gen(args: argparse.Namespace, collect: dict | None = None, *, champions: dict[int, str] | None = None,
            stop: threading.Event | None = None) -> int:
    """`collect`, if given, receives the results (used by the window). `champions`: {id: name}, if already
    known. Raises DataUnavailable, or Stopped once `stop` is set."""
    started = time.monotonic()
    lane = LANE_INPUTS[args.lane]
    data = UggData(args.patch, champions, rank=rank_id(args.rank), stop=stop)
    print("Reading u.gg's data...")
    data.load()
    my_champs, unknown = resolve_champions(args.champs, data.champion_names)
    if unknown:
        print("These champions were not recognized (typo?) and will be skipped:")
        for name in unknown:
            print(f" - {name}")
    else:
        print("All champions were recognized!")
    if not my_champs:
        print("Nothing to do: none of your champions were recognized. Run `alias` to see shortcuts.")
        return 2
    if "Shaco" in my_champs:
        print("Shaco detected. Your teammates have been notified.")

    count = 0

    def downloaded(name: str) -> None:
        nonlocal count
        count += 1
        print(f"[{count}/{len(my_champs)}] Downloaded {name}'s matchups")

    files = data.matchups(my_champs, downloaded)
    print(f"u.gg is showing data for patch {data.patch_label}, {data.rank_label}.")
    for f in files:
        if not f.rows.get(lane):
            print(f"Note: u.gg has no {lane.value} games for {f.champion} on this patch.")

    min_pick = max(0.0, args.min_pick_rate)
    opponents = lane_opponents(files, lane, min_pick)
    print(f"Found {len(opponents)} {lane.value} champions with pick rate >= {min_pick}%.")
    lane_champs = [o.name for o in opponents]
    matchups, failures = matchup_sheet(files, lane, lane_champs)
    for m in matchups:
        print(f"{m.champ_playing} vs {m.champ_against} : [{m.win_rate}%] WR, [{m.matches}] Matches")

    path = write_excel(args.out, my_champs, lane_champs, matchups, patch_label=data.patch_label)
    print(f"Excel saved to : \n'{path}'")
    if collect is not None:
        collect.update(lane=lane, my_champs=my_champs, lane_champs=lane_champs, matchups=matchups, failures=failures,
                       patch=data.patch_label, rank=data.rank_label, excel=path)
    if failures:
        print(f"{len(failures)} matchup(s) have no games on u.gg and are marked N/A:")
        for playing, against, _reason in failures:
            print(f" - {playing} vs {against}")
    print(f"Finished in {time.monotonic() - started:.1f} s")
    return 0 if matchups else 1


def run_cli(work) -> int:
    try:
        return work()
    except DataUnavailable as exc:
        print(f"ERROR: couldn't read u.gg's data: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "alias":
        return cmd_alias()
    return run_cli(lambda: cmd_gen(args))


if __name__ == "__main__":
    sys.exit(main())
