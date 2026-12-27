import os
import unittest
from unittest.mock import patch
from app.tier_engine import score_rows,ordered_patches,demo_tier_rows,rank_members
from app.riot_gate import route_group,interval_seconds
from app.tier_store import valid_match

class TierAlgorithm(unittest.TestCase):
    def test_strong_and_weak_champions_and_small_sample(self):
        rows=[
            {"champion":"Strong","champion_id":1,"role":"MIDDLE","games":2000,"wins":1140},
            {"champion":"Weak","champion_id":2,"role":"MIDDLE","games":2000,"wins":860},
            {"champion":"NeutralRare","champion_id":3,"role":"MIDDLE","games":100,"wins":50},
            {"champion":"Lucky","champion_id":4,"role":"MIDDLE","games":12,"wins":12}]
        output={r["champion"]:r for r in score_rows(rows)}
        self.assertEqual(output["Strong"]["tier"],"S");self.assertEqual(output["Weak"]["tier"],"D")
        self.assertEqual(output["NeutralRare"]["tier"],"B");self.assertIsNone(output["Lucky"]["tier"])
        self.assertNotIn("score",output["Strong"]);self.assertNotIn("_order",output["Strong"])
        self.assertAlmostEqual(sum(x["pick_rate"] for x in output.values()),100,delta=.2)

    def test_no_forced_s_for_uniform_performance(self):
        rows=[{"champion":str(i),"champion_id":i,"role":"TOP","games":1000,"wins":500} for i in range(1,11)]
        self.assertEqual({r["tier"] for r in score_rows(rows)},{"B"})

    def test_recent_patches_and_rank_groups(self):
        self.assertEqual(ordered_patches(["16.2","16.10","16.9","17.1","16.8","unknown"]),["17.1","16.10","16.9","16.8"])
        self.assertNotIn("GOLD",rank_members("EMERALD_PLUS"))
        self.assertIn("CHALLENGER",rank_members("MASTER_PLUS"))
        self.assertTrue(any(r["tier"]=="S" for r in score_rows(demo_tier_rows("ALL"))))

    def test_routes_and_production_floor(self):
        self.assertEqual(route_group("euw1"),route_group("ru"))
        self.assertNotEqual(route_group("euw1"),route_group("kr"))
        with patch.dict(os.environ,{"RIOT_KEY_KIND":"personal","RIOT_SHARED_INTERVAL_SECONDS":".01"}):
            self.assertGreaterEqual(interval_seconds(),1.3)
        with patch.dict(os.environ,{"RIOT_KEY_KIND":"production","RIOT_PRODUCT_APPROVED":"1","RIOT_SHARED_INTERVAL_SECONDS":".1"}):
            self.assertEqual(interval_seconds(),.1)

    def test_only_ranked_completed_match_is_eligible(self):
        good={"queue_id":420,"duration_seconds":1800,"started_at":100000,"participants":[{"role":"TOP","champion_id":1,"win":True}]}
        self.assertTrue(valid_match(good));self.assertFalse(valid_match({**good,"queue_id":0}))
        self.assertFalse(valid_match({**good,"duration_seconds":20}))
        self.assertFalse(valid_match({**good,"game_type":"CUSTOM_GAME"}))
