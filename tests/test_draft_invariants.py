"""Draft validity checks without access to proprietary match files."""

from types import SimpleNamespace
import unittest

from riftledger.draft import evaluate_fearless_draft


def synthetic_catalog():
    return SimpleNamespace(
        team_stats={},
        champion_stats={name: {"wins": 7, "games": 12} for name in ("Amber", "Beryl", "Copper", "Dune")},
        matchup_stats={},
        team_player_pools=lambda *args, **kwargs: [],
        team_fearless_shift=lambda *_: {"ban_impacts": [], "deep_games_3_5": 0},
    )


class DraftInvariants(unittest.TestCase):
    def test_picks_are_disjoint_and_available(self):
        for inputs in (
            {"blue_picks": ["Amber"], "red_picks": ["Amber"]},
            {"blue_picks": ["Beryl"], "fearless_locked": ["Beryl"]},
            {"red_picks": ["Copper"], "bans": ["Copper"]},
            {"game_number": 6},
        ):
            with self.subTest(inputs=inputs), self.assertRaises(ValueError):
                evaluate_fearless_draft(synthetic_catalog(), "Blue", "Red", **inputs)

    def test_synthetic_draft_works_without_grid_data(self):
        result = evaluate_fearless_draft(
            synthetic_catalog(), "Blue", "Red", game_number=3,
            blue_picks=["Amber"], red_picks=["Beryl"], fearless_locked=["Copper"],
        )
        self.assertAlmostEqual(result["blue_win_prob"] + result["red_win_prob"], 1)
        self.assertEqual([x["champion"] for x in result["blue_recommendations"]], ["Dune"])
