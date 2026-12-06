"""Streaming GRID League of Legends macro scouting and Fearless series analyzer."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from compression import zstd
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from .catalog import LoLCatalog

MAP_BOUNDS = {"min_x": 0.0, "max_x": 15000.0, "min_y": -300.0, "max_y": 14700.0}


def iter_jsonl_zst(path: Path) -> Iterator[dict[str, Any]]:
    with zstd.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def _parse_iso(ts: str | None) -> float | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _objective_bucket(event_type: str) -> str | None:
    t = event_type.lower()
    if "slayvoidgrub" in t:
        return "void_grub"
    if "slayriftherald" in t:
        return "rift_herald"
    if "slaybaron" in t:
        return "baron"
    if "slaydragon" in t or "slayelderdragon" in t:
        return "dragon"
    if "destroytower" in t or "destroyed-tower" in t:
        return "tower"
    if "destroyturretplate" in t:
        return "turret_plate"
    if "slayriftscuttler" in t:
        return "scuttler"
    return None


def analyze_lol_series(series_id: str, catalog: LoLCatalog) -> dict[str, Any]:
    """Stream a single GRID LoL .jsonl.zst series and compute macro + Fearless draft analytics."""
    meta = catalog.series_by_id.get(str(series_id))
    if not meta:
        raise ValueError(f"Unknown LoL series_id: {series_id}")
    feed_path = catalog.data_dir / meta["file"]
    if not feed_path.exists():
        raise FileNotFoundError(
            f"Local GRID feed not found: {feed_path}. Sparse-checkout or download {meta['file']} into STL_DATA_DIR."
        )

    # Track sessions cleanly (handle multi-session files such as 2885343)
    sessions: list[dict[str, Any]] = []
    cur_session: dict[str, Any] | None = None

    def new_session() -> dict[str, Any]:
        return {
            "last_full_state": None,
            "objectives_by_game": defaultdict(list),
            "kills_by_game": defaultdict(list),
            "plates_by_game": defaultdict(lambda: defaultdict(Counter)),
            "game_start_ts": {},
            "active_game_id": None,
            "player_team": {},
            "rolled_back_games": set(),
        }

    for env in iter_jsonl_zst(feed_path):
        occ_ts = _parse_iso(env.get("occurredAt"))
        for ev in env.get("events", []):
            etype = ev.get("type", "")
            if etype == "grid-started-feed" or cur_session is None:
                cur_session = new_session()
                sessions.append(cur_session)

            if etype == "series-!started-game":
                tgt_id = (ev.get("target") or {}).get("id")
                if tgt_id:
                    cur_session["rolled_back_games"].add(str(tgt_id))
                continue

            if ev.get("includesFullState") and ev.get("seriesState"):
                ss = ev["seriesState"]
                cur_session["last_full_state"] = ss
                for g in ss.get("games", []):
                    gid = str(g.get("id", ""))
                    if g.get("started") and not g.get("finished"):
                        cur_session["active_game_id"] = gid
                    if gid and gid not in cur_session["game_start_ts"] and g.get("startedAt"):
                        cur_session["game_start_ts"][gid] = _parse_iso(g.get("startedAt"))
                    for t in g.get("teams", []):
                        tid = str(t.get("id", ""))
                        for p in t.get("players", []):
                            pid = str(p.get("id", ""))
                            if pid and tid:
                                cur_session["player_team"][pid] = (tid, t.get("name", ""))

            # Identify game context from partial seriesState if present
            ss_partial = ev.get("seriesState") or {}
            pgames = ss_partial.get("games") or []
            gid = str(pgames[-1]["id"]) if pgames and pgames[-1].get("id") else cur_session["active_game_id"]
            if not gid or gid in cur_session["rolled_back_games"]:
                continue

            if etype == "series-started-game" and occ_ts is not None:
                cur_session["active_game_id"] = gid
                cur_session["game_start_ts"][gid] = occ_ts

            actor = ev.get("actor") or {}
            actor_id = str(actor.get("id", ""))
            actor_state = actor.get("state") or {}
            team_id, team_name = cur_session["player_team"].get(actor_id, ("", ""))

            if etype == "player-killed-player":
                target = ev.get("target") or {}
                tstate = target.get("state") or {}
                pos = (
                    (tstate.get("game") or {}).get("position")
                    or (actor_state.get("game") or {}).get("position")
                    or tstate.get("position")
                    or actor_state.get("position")
                )
                gstart = cur_session["game_start_ts"].get(gid)
                rel_sec = round(occ_ts - gstart, 1) if (occ_ts and gstart and occ_ts >= gstart) else None
                cur_session["kills_by_game"][gid].append(
                    {
                        "time_s": rel_sec,
                        "killer": actor_state.get("name") or actor_id,
                        "victim": tstate.get("name") or str(target.get("id", "")),
                        "team_id": str(actor_state.get("teamId") or team_id),
                        "team_name": team_name,
                        "x": pos.get("x") if isinstance(pos, dict) else None,
                        "y": pos.get("y") if isinstance(pos, dict) else None,
                    }
                )
                continue

            bucket = _objective_bucket(etype)
            if bucket:
                gstart = cur_session["game_start_ts"].get(gid)
                rel_sec = round(occ_ts - gstart, 1) if (occ_ts and gstart and occ_ts >= gstart) else None
                if bucket == "turret_plate":
                    lane = "top" if "top" in etype.lower() else ("mid" if "mid" in etype.lower() else "bot")
                    if team_id:
                        cur_session["plates_by_game"][gid][team_id][lane] += 1
                else:
                    cur_session["objectives_by_game"][gid].append(
                        {
                            "bucket": bucket,
                            "type": etype,
                            "time_s": rel_sec,
                            "player": actor_state.get("name") or actor_id,
                            "team_id": team_id,
                            "team_name": team_name,
                        }
                    )

    # Pick the best valid session (with games and valid=True preferred)
    chosen = None
    for s in sessions:
        fs = s["last_full_state"]
        if fs and fs.get("valid", True) and fs.get("games"):
            chosen = s
            break
    if chosen is None:
        chosen = next((s for s in sessions if s["last_full_state"]), sessions[-1])

    final_state = chosen["last_full_state"] or {}
    games_out: list[dict[str, Any]] = []
    fearless_used_cumulative: set[str] = set()
    team_macro_agg: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "team_id": "",
            "name": "",
            "games": 0,
            "wins": 0,
            "kills": 0,
            "deaths": 0,
            "vision_per_min_sum": 0.0,
            "money_per_min_sum": 0.0,
            "forward_pct_sum": 0.0,
            "void_grubs": 0,
            "dragons": 0,
            "barons": 0,
            "heralds": 0,
            "towers": 0,
            "first_bloods": 0,
            "plates": Counter(),
        }
    )

    for g_idx, g in enumerate(final_state.get("games", []), start=1):
        gid = str(g.get("id", ""))
        if gid in chosen["rolled_back_games"]:
            continue

        # Draft actions
        draft_actions = []
        picks_this_game: list[str] = []
        team_name_by_id = {str(t.get("id", "")): t.get("name", "") for t in g.get("teams", [])}
        for da in sorted(g.get("draftActions", []), key=lambda x: int(x.get("sequenceNumber") or 0)):
            champ = (da.get("draftable") or {}).get("name", "")
            drafter_id = str((da.get("drafter") or {}).get("id", ""))
            action_type = da.get("type", "")
            draft_actions.append(
                {
                    "seq": da.get("sequenceNumber"),
                    "type": action_type,
                    "team_id": drafter_id,
                    "team_name": team_name_by_id.get(drafter_id, drafter_id),
                    "champion": champ,
                }
            )
            if action_type == "pick" and champ:
                picks_this_game.append(champ)

        # Fearless check: champions locked before this game started
        fearless_locked_before = sorted(fearless_used_cumulative)
        overlap = sorted(set(picks_this_game) & fearless_used_cumulative)
        fearless_used_cumulative.update(picks_this_game)

        # Objectives summary
        objs = chosen["objectives_by_game"].get(gid, [])
        obj_counts: dict[str, Counter] = defaultdict(Counter)
        first_dragon = None
        first_grub = None
        first_tower = None
        for o in objs:
            tid = o["team_id"]
            b = o["bucket"]
            if tid:
                obj_counts[tid][b] += 1
            if b == "dragon" and first_dragon is None:
                first_dragon = o
            if b == "void_grub" and first_grub is None:
                first_grub = o
            if b == "tower" and first_tower is None:
                first_tower = o

        teams_out = []
        for t in g.get("teams", []):
            tid = str(t.get("id", ""))
            tname = t.get("name", "")
            oc = obj_counts[tid]
            plates = chosen["plates_by_game"][gid][tid]
            players_out = []
            for p in t.get("players", []):
                players_out.append(
                    {
                        "name": p.get("name", ""),
                        "champion": (p.get("character") or {}).get("name", ""),
                        "kills": p.get("kills", 0),
                        "deaths": p.get("deaths", 0),
                        "assists": p.get("killAssistsGiven", 0),
                        "vision_score": round(float(p.get("visionScore") or 0.0), 1),
                        "vision_per_min": round(float(p.get("visionScorePerMinute") or 0.0), 2),
                        "dpm": round(float(p.get("damagePerMinute") or 0.0), 1),
                        "gpm": round(float(p.get("moneyPerMinute") or 0.0), 1),
                        "forward_pct": round(float(p.get("forwardPercentage") or 0.0), 1),
                    }
                )
            t_vpm = round(float(t.get("visionScorePerMinute") or 0.0), 2)
            t_mpm = round(float(t.get("moneyPerMinute") or 0.0), 1)
            t_fwd = round(float(t.get("forwardPercentage") or 0.0), 1)
            teams_out.append(
                {
                    "team_id": tid,
                    "name": tname,
                    "side": t.get("side", ""),
                    "won": bool(t.get("won")),
                    "kills": t.get("kills", 0),
                    "deaths": t.get("deaths", 0),
                    "first_kill": bool(t.get("firstKill")),
                    "net_worth": t.get("netWorth", 0),
                    "money_diff": t.get("moneyDifference", 0),
                    "vision_per_min": t_vpm,
                    "money_per_min": t_mpm,
                    "forward_pct": t_fwd,
                    "void_grubs": oc["void_grub"],
                    "dragons": oc["dragon"],
                    "barons": oc["baron"],
                    "rift_heralds": oc["rift_herald"],
                    "towers": oc["tower"],
                    "plates": dict(plates),
                    "players": players_out,
                }
            )
            agg = team_macro_agg[tid]
            agg["team_id"] = tid
            agg["name"] = tname
            agg["games"] += 1
            if t.get("won"):
                agg["wins"] += 1
            agg["kills"] += int(t.get("kills") or 0)
            agg["deaths"] += int(t.get("deaths") or 0)
            agg["vision_per_min_sum"] += t_vpm
            agg["money_per_min_sum"] += t_mpm
            agg["forward_pct_sum"] += t_fwd
            agg["void_grubs"] += oc["void_grub"]
            agg["dragons"] += oc["dragon"]
            agg["barons"] += oc["baron"]
            agg["heralds"] += oc["rift_herald"]
            agg["towers"] += oc["tower"]
            if t.get("firstKill"):
                agg["first_bloods"] += 1
            agg["plates"].update(plates)

        games_out.append(
            {
                "game_number": g.get("sequenceNumber") or g_idx,
                "game_id": gid,
                "duration": g.get("duration"),
                "teams": teams_out,
                "draft_actions": draft_actions,
                "fearless_locked_count_before": len(fearless_locked_before),
                "fearless_overlap_picks": overlap,
                "first_dragon": first_dragon,
                "first_grub": first_grub,
                "first_tower": first_tower,
                "kills": chosen["kills_by_game"].get(gid, []),
            }
        )

    team_summaries = []
    for tid, agg in team_macro_agg.items():
        n = max(agg["games"], 1)
        team_summaries.append(
            {
                "team_id": tid,
                "name": agg["name"],
                "games": agg["games"],
                "wins": agg["wins"],
                "kills": agg["kills"],
                "deaths": agg["deaths"],
                "avg_vision_per_min": round(agg["vision_per_min_sum"] / n, 2),
                "avg_money_per_min": round(agg["money_per_min_sum"] / n, 1),
                "avg_forward_pct": round(agg["forward_pct_sum"] / n, 1),
                "void_grubs": agg["void_grubs"],
                "dragons": agg["dragons"],
                "barons": agg["barons"],
                "rift_heralds": agg["heralds"],
                "towers": agg["towers"],
                "first_bloods": agg["first_bloods"],
                "plates": dict(agg["plates"]),
            }
        )
    team_summaries.sort(key=lambda x: (0 if "cloud9" in x["name"].lower() else 1, -x["wins"], x["name"]))

    return {
        "series_id": str(series_id),
        "event": meta["event"],
        "stage": meta["stage"],
        "scheduled_start": meta["scheduled_start"],
        "teams_label": meta["teams"],
        "valid": bool(final_state.get("valid", True)),
        "map_bounds": MAP_BOUNDS,
        "fearless_total_unique_champions": len(fearless_used_cumulative),
        "fearless_pool": sorted(fearless_used_cumulative),
        "team_summaries": team_summaries,
        "games": games_out,
    }


def build_how_to_win_brief(analysis: dict[str, Any]) -> str:
    """Generate a concise Markdown coaching & counter-strategy brief for a LoL series."""
    lines = [
        f"# C9 RiftLedger — Macro & Fearless Brief ({analysis['teams_label']})",
        "",
        f"- **Series ID**: `{analysis['series_id']}` | **Event**: {analysis['event']} ({analysis['stage']})",
        f"- **Games Played**: `{len(analysis['games'])}` | **Fearless Champions Consumed**: `{analysis['fearless_total_unique_champions']}`",
        "",
        "## Team Macro Comparison",
        "",
        "| Team | W-L | Kills | First Bloods | Void Grubs | Dragons | Barons | Avg Vision/min | Avg Gold/min | Forward % |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for ts in analysis["team_summaries"]:
        losses = ts["games"] - ts["wins"]
        lines.append(
            f"| {ts['name']} | {ts['wins']}-{losses} | {ts['kills']} | {ts['first_bloods']} | "
            f"{ts['void_grubs']} | {ts['dragons']} | {ts['barons']} | {ts['avg_vision_per_min']} | "
            f"{ts['avg_money_per_min']} | {ts['avg_forward_pct']}% |"
        )

    lines.extend(["", "## How to Win — Key Macro Levers", ""])
    if len(analysis["team_summaries"]) == 2:
        t0, t1 = analysis["team_summaries"][0], analysis["team_summaries"][1]
        grub_diff = t0["void_grubs"] - t1["void_grubs"]
        drake_diff = t0["dragons"] - t1["dragons"]
        vpm_diff = round(t0["avg_vision_per_min"] - t1["avg_vision_per_min"], 2)
        lines.append(
            f"- **Objective Priority**: {t0['name']} vs {t1['name']} Void Grubs delta is `{grub_diff:+d}` "
            f"and Dragon delta is `{drake_diff:+d}` across `{t0['games']}` games."
        )
        lines.append(
            f"- **Vision Control**: {t0['name']} averaged `{t0['avg_vision_per_min']}` vision/min vs "
            f"`{t1['avg_vision_per_min']}` ({vpm_diff:+.2f} vision/min)."
        )
        lines.append(
            f"- **Fearless Pool Pressure**: `{analysis['fearless_total_unique_champions']}` unique champions were "
            f"locked across the series; Game 4 started with `{analysis['games'][-1]['fearless_locked_count_before']}` champions already eliminated."
        )

    lines.extend(["", "## Game-by-Game Draft & Objectives", ""])
    for g in analysis["games"]:
        t_desc = " vs ".join(f"{t['name']} ({t['side']}, {'WIN' if t['won'] else 'LOSS'}, {t['kills']}K)" for t in g["teams"])
        lines.append(f"### Game {g['game_number']} — {t_desc}")
        lines.append(f"- Fearless locked before draft: `{g['fearless_locked_count_before']}` champions")
        picks = [f"{a['team_name']}: {a['champion']}" for a in g["draft_actions"] if a["type"] == "pick"]
        bans = [f"{a['team_name']}: {a['champion']}" for a in g["draft_actions"] if a["type"] == "ban"]
        if bans:
            lines.append(f"- Bans: {', '.join(bans)}")
        if picks:
            lines.append(f"- Picks: {', '.join(picks)}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"
