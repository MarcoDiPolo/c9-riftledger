"""Fast metadata-first catalog for League of Legends GRID series and Fearless champion pools."""

from __future__ import annotations

import csv
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


def resolve_data_dir(explicit: str | Path | None = None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    env = os.environ.get("STL_DATA_DIR")
    if env:
        return Path(env).resolve()
    # Default sibling directory next to c9-riftledger
    candidate = Path(__file__).resolve().parents[2] / "stl-hackathon-2026-grid-starter"
    if candidate.exists():
        return candidate
    return Path("../stl-hackathon-2026-grid-starter").resolve()


class LoLCatalog:
    """Indexes meta/*.csv and lol/series.csv for LoL without opening any .zst feed."""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.data_dir = resolve_data_dir(data_dir)
        self.series_by_id: dict[str, dict[str, Any]] = {}
        self.teams_by_id: dict[str, dict[str, Any]] = {}
        self.games: list[dict[str, Any]] = []
        self.valid_game_keys: set[tuple[str, str, str]] = set()
        self.rosters_by_game: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        self.champion_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"games": 0, "wins": 0})
        self.team_stats: dict[str, dict[str, Any]] = {}
        self.player_pools: dict[str, dict[str, dict[str, dict[str, int]]]] = defaultdict(
            lambda: defaultdict(lambda: defaultdict(lambda: {"games": 0, "wins": 0, "g3plus": 0}))
        )
        self.matchup_stats: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: {"games": 0, "wins": 0})
        self._load()

    def _read_csv(self, rel_path: str) -> list[dict[str, str]]:
        path = self.data_dir / rel_path
        if not path.exists():
            return []
        with path.open("r", encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def _load(self) -> None:
        for row in self._read_csv("lol/series.csv"):
            sid = row["series_id"]
            feed_path = self.data_dir / row["file"]
            row["local_available"] = feed_path.exists()
            row["is_cloud9"] = "cloud9" in row["teams"].lower()
            self.series_by_id[sid] = row

        for row in self._read_csv("meta/teams.csv"):
            if row.get("title") == "lol":
                self.teams_by_id[row["team_id"]] = row

        game_winner: dict[tuple[str, str], str] = {}
        game_number_map: dict[tuple[str, str], int] = {}
        team_acc: dict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "team_id": "",
                "name": "",
                "games": 0,
                "wins": 0,
                "blue_games": 0,
                "blue_wins": 0,
                "red_games": 0,
                "red_wins": 0,
                "patches": Counter(),
                "champions": defaultdict(lambda: {"games": 0, "wins": 0}),
            }
        )

        for row in self._read_csv("meta/games.csv"):
            if row.get("title") != "lol":
                continue
            if str(row.get("session_valid", "True")).lower() != "true":
                continue
            if str(row.get("finished", "True")).lower() != "true":
                continue
            self.games.append(row)
            key = (row["series_id"], row["game_id"], row.get("session", "1"))
            self.valid_game_keys.add(key)
            gk = (row["series_id"], row["game_id"])
            winner_id = row.get("winner_team_id", "")
            game_winner[gk] = winner_id
            try:
                game_number_map[gk] = int(row.get("game_number") or 1)
            except ValueError:
                game_number_map[gk] = 1

            for idx in ("1", "2"):
                tid = row[f"team{idx}_id"]
                tname = row[f"team{idx}_name"]
                side = (row.get(f"team{idx}_side") or "").lower()
                won = tid == winner_id and bool(winner_id)
                acc = team_acc[tid]
                acc["team_id"] = tid
                acc["name"] = self.teams_by_id.get(tid, {}).get("name") or tname
                acc["games"] += 1
                if won:
                    acc["wins"] += 1
                if side == "blue":
                    acc["blue_games"] += 1
                    if won:
                        acc["blue_wins"] += 1
                elif side == "red":
                    acc["red_games"] += 1
                    if won:
                        acc["red_wins"] += 1
                if row.get("patch"):
                    acc["patches"][row["patch"]] += 1

        for row in self._read_csv("meta/rosters.csv"):
            if row.get("title") != "lol":
                continue
            key = (row["series_id"], row["game_id"], row.get("session", "1"))
            if key not in self.valid_game_keys:
                continue
            gk = (row["series_id"], row["game_id"])
            self.rosters_by_game[gk].append(row)
            tid = row["team_id"]
            champ = row["character_name"]
            player = row["player_name"]
            if not champ:
                continue
            won = tid == game_winner.get(gk, "") and bool(game_winner.get(gk, ""))
            gnum = game_number_map.get(gk, 1)

            self.champion_stats[champ]["games"] += 1
            if won:
                self.champion_stats[champ]["wins"] += 1

            if tid in team_acc:
                team_acc[tid]["champions"][champ]["games"] += 1
                if won:
                    team_acc[tid]["champions"][champ]["wins"] += 1

            pstat = self.player_pools[tid][player][champ]
            pstat["games"] += 1
            if won:
                pstat["wins"] += 1
            if gnum >= 3:
                pstat["g3plus"] += 1

        # Build pairwise opposing champion matchup stats (champ A vs champ B)
        for gk, roster in self.rosters_by_game.items():
            winner_id = game_winner.get(gk, "")
            by_team: dict[str, list[str]] = defaultdict(list)
            for r in roster:
                if r.get("character_name"):
                    by_team[r["team_id"]].append(r["character_name"])
            tids = list(by_team.keys())
            if len(tids) != 2:
                continue
            t1, t2 = tids[0], tids[1]
            t1_won = t1 == winner_id
            for c1 in by_team[t1]:
                for c2 in by_team[t2]:
                    m1 = self.matchup_stats[(c1, c2)]
                    m1["games"] += 1
                    if t1_won:
                        m1["wins"] += 1
                    m2 = self.matchup_stats[(c2, c1)]
                    m2["games"] += 1
                    if not t1_won:
                        m2["wins"] += 1

        # Finalize team summaries
        for tid, acc in team_acc.items():
            games = acc["games"]
            b_g = acc["blue_games"]
            r_g = acc["red_games"]
            top_champs = sorted(
                (
                    {
                        "champion": c,
                        "games": st["games"],
                        "wins": st["wins"],
                        "win_rate": round(st["wins"] / st["games"], 4) if st["games"] else 0.0,
                    }
                    for c, st in acc["champions"].items()
                ),
                key=lambda x: (-x["games"], -x["win_rate"], x["champion"]),
            )
            self.team_stats[tid] = {
                "team_id": tid,
                "name": acc["name"],
                "games": games,
                "wins": acc["wins"],
                "win_rate": round(acc["wins"] / games, 4) if games else 0.0,
                "blue_games": b_g,
                "blue_win_rate": round(acc["blue_wins"] / b_g, 4) if b_g else 0.0,
                "red_games": r_g,
                "red_win_rate": round(acc["red_wins"] / r_g, 4) if r_g else 0.0,
                "top_champions": top_champs[:20],
            }

    def list_series(self, local_only: bool = False, cloud9_only: bool = False) -> list[dict[str, Any]]:
        rows = list(self.series_by_id.values())
        if local_only:
            rows = [r for r in rows if r["local_available"]]
        if cloud9_only:
            rows = [r for r in rows if r["is_cloud9"]]
        rows.sort(key=lambda r: (not r["local_available"], not r["is_cloud9"], r["scheduled_start"]), reverse=False)
        # Re-sort newest-first within each priority bucket
        rows.sort(
            key=lambda r: (
                1 if r["local_available"] else 0,
                1 if r["is_cloud9"] else 0,
                r["scheduled_start"],
            ),
            reverse=True,
        )
        return rows

    def list_teams(self, min_games: int = 5) -> list[dict[str, Any]]:
        teams = [t for t in self.team_stats.values() if t["games"] >= min_games]
        teams.sort(key=lambda t: (0 if "cloud9" in t["name"].lower() else 1, -t["games"], t["name"]))
        return teams

    def find_team_id(self, query: str) -> str | None:
        q = query.strip().lower()
        for tid, info in self.team_stats.items():
            if tid == query or info["name"].lower() == q:
                return tid
        for tid, info in self.team_stats.items():
            if q in info["name"].lower():
                return tid
        return None

    def team_player_pools(self, team_id: str, limit_champs: int = 10) -> list[dict[str, Any]]:
        pools = self.player_pools.get(team_id, {})
        result = []
        for player_name, champs in pools.items():
            total_games = sum(st["games"] for st in champs.values())
            champ_list = sorted(
                (
                    {
                        "champion": c,
                        "games": st["games"],
                        "wins": st["wins"],
                        "win_rate": round(st["wins"] / st["games"], 4) if st["games"] else 0.0,
                        "g3plus": st["g3plus"],
                    }
                    for c, st in champs.items()
                ),
                key=lambda x: (-x["games"], -x["win_rate"], x["champion"]),
            )
            result.append(
                {
                    "player": player_name,
                    "games": total_games,
                    "unique_champions": len(champs),
                    "champions": champ_list[:limit_champs],
                }
            )
        result.sort(key=lambda x: (-x["games"], x["player"]))
        return result[:8]

    def team_fearless_shift(self, team_id: str) -> dict[str, Any]:
        """Quantify how a team's draft & win rate shift in Fearless Games 3-5 vs Games 1-2."""
        early_g = early_w = deep_g = deep_w = 0
        g1_champs: Counter[str] = Counter()
        early_champs: Counter[str] = Counter()
        deep_champs: Counter[str] = Counter()
        team_game_rows: list[tuple[int, bool, set[str]]] = []

        for g in self.games:
            tids = (g["team1_id"], g["team2_id"])
            if team_id not in tids:
                continue
            gk = (g["series_id"], g["game_id"])
            won = g.get("winner_team_id") == team_id
            try:
                gnum = int(g.get("game_number") or 1)
            except ValueError:
                gnum = 1
            champs = {
                r["character_name"]
                for r in self.rosters_by_game.get(gk, [])
                if r["team_id"] == team_id and r.get("character_name")
            }
            team_game_rows.append((gnum, won, champs))
            if gnum == 1:
                g1_champs.update(champs)
            if gnum <= 2:
                early_g += 1
                if won:
                    early_w += 1
                early_champs.update(champs)
            else:
                deep_g += 1
                if won:
                    deep_w += 1
                deep_champs.update(champs)

        early_wr = round(early_w / early_g, 4) if early_g else 0.0
        deep_wr = round(deep_w / deep_g, 4) if deep_g else 0.0
        g1_total = sum(1 for gnum, _, _ in team_game_rows if gnum == 1) or 1

        # Compute empirical "With vs Without" ban-target impact statements
        ban_impacts: list[dict[str, Any]] = []
        for champ, g1_cnt in g1_champs.most_common(12):
            with_g = with_w = without_g = without_w = 0
            for _, won, champs in team_game_rows:
                if champ in champs:
                    with_g += 1
                    if won:
                        with_w += 1
                else:
                    without_g += 1
                    if won:
                        without_w += 1
            if with_g >= 3 and without_g >= 3:
                wr_with = with_w / with_g
                wr_without = without_w / without_g
                drop_pp = round((wr_with - wr_without) * 100.0, 1)
                if drop_pp > 0:
                    ban_impacts.append(
                        {
                            "champion": champ,
                            "g1_pick_rate_pct": round(100.0 * g1_cnt / g1_total, 1),
                            "games_with": with_g,
                            "wr_with_pct": round(wr_with * 100.0, 1),
                            "games_without": without_g,
                            "wr_without_pct": round(wr_without * 100.0, 1),
                            "wr_drop_pp": drop_pp,
                        }
                    )
        ban_impacts.sort(key=lambda x: (-x["wr_drop_pp"], -x["games_with"]))

        return {
            "team_id": team_id,
            "team_name": self.team_stats.get(team_id, {}).get("name", team_id),
            "early_games_1_2": early_g,
            "early_wr_pct": round(early_wr * 100.0, 1),
            "deep_games_3_5": deep_g,
            "deep_wr_pct": round(deep_wr * 100.0, 1),
            "fearless_delta_pp": round((deep_wr - early_wr) * 100.0, 1),
            "top_early_picks": [{"champion": c, "count": n} for c, n in early_champs.most_common(6)],
            "top_deep_picks": [{"champion": c, "count": n} for c, n in deep_champs.most_common(6)],
            "ban_impacts": ban_impacts[:4],
        }

    def summary(self) -> dict[str, Any]:
        local_count = sum(1 for r in self.series_by_id.values() if r["local_available"])
        c9_series = sum(1 for r in self.series_by_id.values() if r["is_cloud9"])
        return {
            "total_series": len(self.series_by_id),
            "local_series": local_count,
            "cloud9_series": c9_series,
            "valid_games": len(self.games),
            "unique_champions": len(self.champion_stats),
            "teams": len(self.team_stats),
        }
