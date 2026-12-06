"""CLI entrypoint for C9 RiftLedger."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .catalog import LoLCatalog
from .draft import evaluate_fearless_draft
from .engine import analyze_lol_series, build_how_to_win_brief
from .server import run_server

FORBIDDEN_EXTS = {".zst", ".jsonl", ".parquet", ".sqlite", ".duckdb"}
FORBIDDEN_NAMES = {"stl-hackathon-2026-grid-starter", "series.csv", "games.csv", "rosters.csv"}


def check_compliance(project_root: Path) -> list[str]:
    violations: list[str] = []
    for p in project_root.rglob("*"):
        if ".git" in p.parts or "__pycache__" in p.parts:
            continue
        if p.name in FORBIDDEN_NAMES or p.suffix.lower() in FORBIDDEN_EXTS:
            violations.append(str(p.relative_to(project_root)))
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="riftledger", description="C9 RiftLedger — LoL Macro Scouting & Fearless Draft")
    parser.add_argument("--data-dir", help="Path to local stl-hackathon-2026-grid-starter clone")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check-compliance", help="Verify zero licensed GRID data files exist in this project repo")

    p_ls = sub.add_parser("list-series", help="List League of Legends GRID series")
    p_ls.add_argument("--local", action="store_true")
    p_ls.add_argument("--cloud9", action="store_true")

    p_rep = sub.add_parser("report", help="Generate Markdown Macro & Fearless Coach Brief for a LoL series")
    p_rep.add_argument("series_id")

    p_dr = sub.add_parser("draft-eval", help="Evaluate a Fearless Draft state between two teams")
    p_dr.add_argument("--blue", required=True, help="Blue team name or ID")
    p_dr.add_argument("--red", required=True, help="Red team name or ID")
    p_dr.add_argument("--game", type=int, default=1)
    p_dr.add_argument("--locked", default="", help="Comma-separated Fearless-locked champions")
    p_dr.add_argument("--blue-picks", default="")
    p_dr.add_argument("--red-picks", default="")
    p_dr.add_argument("--bans", default="")

    p_srv = sub.add_parser("serve", help="Start local interactive Macro & Fearless Draft workbench")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8766)

    args = parser.parse_args(argv)

    if args.cmd == "check-compliance":
        root = Path(__file__).resolve().parents[1]
        bad = check_compliance(root)
        if bad:
            print("LICENSE COMPLIANCE FAILED:", bad, file=sys.stderr)
            return 1
        print(f"LICENSE COMPLIANCE OK — zero GRID data files inside {root}")
        return 0

    catalog = LoLCatalog(args.data_dir)

    if args.cmd == "list-series":
        for row in catalog.list_series(local_only=args.local, cloud9_only=args.cloud9)[:25]:
            tag = "LOCAL" if row["local_available"] else "INDEX"
            print(f"[{tag}] {row['series_id']} | {row['scheduled_start'][:10]} | {row['event']} | {row['teams']}")
        return 0

    if args.cmd == "report":
        analysis = analyze_lol_series(args.series_id, catalog)
        print(build_how_to_win_brief(analysis))
        return 0

    if args.cmd == "draft-eval":
        b_id = catalog.find_team_id(args.blue) or args.blue
        r_id = catalog.find_team_id(args.red) or args.red
        res = evaluate_fearless_draft(
            catalog=catalog,
            blue_team_id=b_id,
            red_team_id=r_id,
            game_number=args.game,
            fearless_locked=[x for x in args.locked.split(",") if x.strip()],
            blue_picks=[x for x in args.blue_picks.split(",") if x.strip()],
            red_picks=[x for x in args.red_picks.split(",") if x.strip()],
            bans=[x for x in args.bans.split(",") if x.strip()],
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "serve":
        run_server(catalog, host=args.host, port=args.port)
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
