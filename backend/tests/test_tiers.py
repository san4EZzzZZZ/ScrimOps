import unittest
import json
import zlib

from app.lol import calculate_tiers, pack_collector_match


class TierTests(unittest.TestCase):
    def test_counts_positions_and_wins_without_ranking_small_samples(self):
        matches = [{"participants": [
            {"champion_id": 1, "champion": "Annie", "role": "MIDDLE", "win": True},
            {"champion_id": 2, "champion": "Olaf", "role": "TOP", "win": False},
            {"champion_id": 3, "champion": "Invalid", "role": "", "win": True},
        ]}]
        result = calculate_tiers(matches, "MIDDLE")
        self.assertEqual(len(result), 1)
        self.assertEqual((result[0]["games"], result[0]["wins"], result[0]["win_rate"]), (1, 1, 100.0))
        self.assertIsNone(result[0]["tier"])

    def test_threshold_and_tier(self):
        matches = [{"participants": [{"champion_id": champion, "champion": f"C{champion}",
                                      "role": "MIDDLE", "win": i < (65 if champion == 1 else 50)}
                                     for champion in range(1, 11)]} for i in range(100)]
        result = calculate_tiers(matches)
        self.assertEqual(result[0]["tier"], "S")
        self.assertEqual(result[0]["games"], 100)

    def test_missing_bans_and_sample_uncertainty(self):
        games = [{"participants": [{"champion_id": 1, "champion": "Annie", "role": "MIDDLE", "win": True}]}]
        result = calculate_tiers(games)[0]
        self.assertIsNone(result["ban_rate"])
        self.assertLess(result["confidence_low"], result["win_rate"])
        self.assertEqual(result["pick_rate"], 100.0)

    def test_ban_rates_use_only_matches_with_ban_data(self):
        games = [{"bans": [1, 1], "participants": [{"champion_id": 1, "champion": "Annie", "role": "MIDDLE", "win": True}]},
                 {"participants": [{"champion_id": 1, "champion": "Annie", "role": "MIDDLE", "win": False}]}]
        result = calculate_tiers(games)[0]
        self.assertEqual(result["ban_rate"], 100.0)

    def test_lossless_compression_and_statistics_projection(self):
        match = {"id": "RU_1", "queue_id": 420, "started_at": 1000,
                 "duration_seconds": 1200, "bans": [1], "other": "история",
                 "participants": [{"champion_id": 1, "champion": "Annie", "role": "MIDDLE",
                                   "win": True, "items": [1, 2], "game_name": "Игрок"}]}
        payload, stats = pack_collector_match(match)
        self.assertEqual(json.loads(zlib.decompress(payload)), match)
        self.assertEqual(calculate_tiers([stats]), calculate_tiers([match]))


if __name__ == "__main__":
    unittest.main()
