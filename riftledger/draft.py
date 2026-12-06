"""Fearless Draft Engine: pool depletion, Cloud9 recommendations, and live winrate estimator."""

from __future__ import annotations

import math
from typing import Any

from .catalog import LoLCatalog


def _logit(p: float) -> float:
    p = min(max(p, 0.05), 0.95)
    return math.log(p / (1.0 - p))


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def _shrunk_wr(wins: int, games: int, prior: float = 0.5, strength: float = 10.0) -> float:
    return (wins + prior * strength) / (games + strength)


def evaluate_fearless_draft(
    catalog: LoLCatalog,
    blue_team_id: str,
    red_team_id: str,
    game_number: int = 1,
    fearless_locked: list[str] | None = None,
    blue_picks: list[str] | None = None,
    red_picks: list[str] | None = None,
    bans: list[str] | None = None,
) -> dict[str, Any]:
    """Estimate live Blue vs Red win probability and recommend Fearless picks & bans."""
    locked_set = {c.strip() for c in (fearless_locked or []) if c.strip()}
    blue_set = [c.strip() for c in (blue_picks or []) if c.strip()]
    red_set = [c.strip() for c in (red_picks or []) if c.strip()]
    ban_set = {c.strip() for c in (bans or []) if c.strip()}
    if not 1 <= game_number <= 5:
        raise ValueError("Game number must be between 1 and 5.")
    picks = blue_set + red_set
    if len(blue_set) > 5 or len(red_set) > 5:
        raise ValueError("Each team can pick at most five champions.")
    if len(picks) != len(set(picks)):
        raise ValueError("A champion cannot be picked more than once.")
    if conflicts := set(picks) & (locked_set | ban_set):
        raise ValueError("Unavailable picks: " + ", ".join(sorted(conflicts)))
    unavailable = locked_set | set(blue_set) | set(red_set) | ban_set

    blue_info = catalog.team_stats.get(blue_team_id, {"name": blue_team_id, "blue_win_rate": 0.52, "blue_games": 0})
    red_info = catalog.team_stats.get(red_team_id, {"name": red_team_id, "red_win_rate": 0.48, "red_games": 0})

    # 1. Baseline side + team strength logit
    b_side_wr = _shrunk_wr(
        int(round(blue_info.get("blue_win_rate", 0.52) * blue_info.get("blue_games", 0))),
        blue_info.get("blue_games", 0),
        prior=0.52,
        strength=12.0,
    )
    r_side_wr = _shrunk_wr(
        int(round(red_info.get("red_win_rate", 0.48) * red_info.get("red_games", 0))),
        red_info.get("red_games", 0),
        prior=0.48,
        strength=12.0,
    )
    side_term = 0.55 * (_logit(b_side_wr) - _logit(r_side_wr))

    # 2. Champion meta strength + team comfort
    blue_champ_map = {c["champion"]: c for c in blue_info.get("top_champions", [])}
    red_champ_map = {c["champion"]: c for c in red_info.get("top_champions", [])}

    def champ_value(champ: str, team_map: dict[str, dict[str, Any]]) -> float:
        gstat = catalog.champion_stats.get(champ, {"games": 0, "wins": 0})
        meta_wr = _shrunk_wr(gstat["wins"], gstat["games"], prior=0.50, strength=18.0)
        tstat = team_map.get(champ)
        comfort_bonus = 0.0
        if tstat:
            twr = _shrunk_wr(tstat["wins"], tstat["games"], prior=meta_wr, strength=6.0)
            comfort_bonus = 0.35 * (_logit(twr) - _logit(meta_wr)) + min(tstat["games"] * 0.015, 0.12)
        return 0.45 * _logit(meta_wr) + comfort_bonus

    blue_draft_score = sum(champ_value(c, blue_champ_map) for c in blue_set)
    red_draft_score = sum(champ_value(c, red_champ_map) for c in red_set)

    # 3. Direct head-to-head matchup term across picked champions
    matchup_term = 0.0
    matchup_pairs = 0
    for bc in blue_set:
        for rc in red_set:
            ms = catalog.matchup_stats.get((bc, rc))
            if ms and ms["games"] >= 4:
                mwr = _shrunk_wr(ms["wins"], ms["games"], prior=0.50, strength=10.0)
                matchup_term += 0.25 * _logit(mwr)
                matchup_pairs += 1

    total_logit = side_term + (blue_draft_score - red_draft_score) + matchup_term
    blue_prob = round(_sigmoid(total_logit), 4)
    red_prob = round(1.0 - blue_prob, 4)

    # 4. Recommend top available picks for Blue & Red + target bans against Opponent
    def recommend_picks(team_id: str, opp_picks: list[str], top_k: int = 8) -> list[dict[str, Any]]:
        tinfo = catalog.team_stats.get(team_id, {})
        tmap = {c["champion"]: c for c in tinfo.get("top_champions", [])}
        scored = []
        for champ, gstat in catalog.champion_stats.items():
            if champ in unavailable or gstat["games"] < 8:
                continue
            val = champ_value(champ, tmap)
            counter_delta = 0.0
            for oc in opp_picks:
                ms = catalog.matchup_stats.get((champ, oc))
                if ms and ms["games"] >= 4:
                    counter_delta += 0.25 * _logit(_shrunk_wr(ms["wins"], ms["games"], prior=0.50, strength=10.0))
            total = val + counter_delta
            tstat = tmap.get(champ, {"games": 0, "wins": 0})
            scored.append(
                {
                    "champion": champ,
                    "score": round(total, 3),
                    "meta_games": gstat["games"],
                    "meta_wr": round(gstat["wins"] / gstat["games"], 4),
                    "team_games": tstat["games"],
                    "team_wr": round(tstat["wins"] / tstat["games"], 4) if tstat["games"] else None,
                    "counter_delta": round(counter_delta, 3),
                }
            )
        scored.sort(key=lambda x: (-x["score"], -x["team_games"], -x["meta_games"]))
        return scored[:top_k]

    def recommend_bans(opp_team_id: str, top_k: int = 5) -> list[dict[str, Any]]:
        opp_info = catalog.team_stats.get(opp_team_id, {})
        bans_out = []
        for c in opp_info.get("top_champions", []):
            if c["champion"] in unavailable:
                continue
            threat = c["games"] * (0.5 + c["win_rate"])
            bans_out.append(
                {
                    "champion": c["champion"],
                    "opp_games": c["games"],
                    "opp_wr": c["win_rate"],
                    "threat_score": round(threat, 2),
                }
            )
        bans_out.sort(key=lambda x: (-x["threat_score"], -x["opp_games"]))
        return bans_out[:top_k]

    # 5. Player Fearless pool health (remaining comfort picks per player)
    def pool_health(team_id: str) -> list[dict[str, Any]]:
        out = []
        for p in catalog.team_player_pools(team_id, limit_champs=12):
            avail = [c for c in p["champions"] if c["champion"] not in unavailable]
            locked = [c["champion"] for c in p["champions"] if c["champion"] in locked_set]
            out.append(
                {
                    "player": p["player"],
                    "total_games": p["games"],
                    "remaining_comfort": avail[:5],
                    "fearless_locked": locked,
                    "squeeze_alert": len(avail) <= 2 and p["games"] >= 10,
                }
            )
        return out

    red_shift = catalog.team_fearless_shift(red_team_id)
    blue_shift = catalog.team_fearless_shift(blue_team_id)
    how_to_win: list[str] = []
    for bi in red_shift["ban_impacts"][:2]:
        how_to_win.append(
            f"{red_shift['team_name']} wins {bi['wr_with_pct']}% with {bi['champion']} ({bi['games_with']}g, "
            f"{bi['g1_pick_rate_pct']}% Game-1 pick rate) vs {bi['wr_without_pct']}% without it ({bi['games_without']}g) — "
            f"observed gap: {bi['wr_drop_pp']} pp; not a causal ban effect."
        )
    if red_shift["deep_games_3_5"] >= 3:
        how_to_win.append(
            f"Fearless Shift (G3-5): {red_shift['team_name']} moves from {red_shift['early_wr_pct']}% WR in G1-2 "
            f"({red_shift['early_games_1_2']}g) to {red_shift['deep_wr_pct']}% WR in G3-5 ({red_shift['deep_games_3_5']}g, "
            f"{red_shift['fearless_delta_pp']:+.1f} pp)."
        )

    return {
        "game_number": game_number,
        "blue_team": {"team_id": blue_team_id, "name": blue_info.get("name", blue_team_id)},
        "red_team": {"team_id": red_team_id, "name": red_info.get("name", red_team_id)},
        "blue_win_prob": blue_prob,
        "red_win_prob": red_prob,
        "components": {
            "side_and_team_logit": round(side_term, 3),
            "blue_draft_score": round(blue_draft_score, 3),
            "red_draft_score": round(red_draft_score, 3),
            "matchup_delta": round(matchup_term, 3),
            "matchup_pairs_evaluated": matchup_pairs,
        },
        "unavailable_count": len(unavailable),
        "fearless_locked_count": len(locked_set),
        "blue_recommendations": recommend_picks(blue_team_id, red_set),
        "red_recommendations": recommend_picks(red_team_id, blue_set),
        "recommended_bans_vs_red": recommend_bans(red_team_id),
        "recommended_bans_vs_blue": recommend_bans(blue_team_id),
        "blue_pool_health": pool_health(blue_team_id),
        "red_pool_health": pool_health(red_team_id),
        "red_fearless_shift": red_shift,
        "blue_fearless_shift": blue_shift,
        "how_to_win_counter_strats": how_to_win,
    }
