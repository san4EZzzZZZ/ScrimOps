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

    def test_aram_modes_require_complete_non_custom_games(self):
        players=[{"champion":f"C{i}","champion_id":i+1,"puuid":f"P{i}","role":"","win":i<5} for i in range(10)]
        for queue in (450,2400):
            match={"queue_id":queue,"duration_seconds":1200,"started_at":100000,"participants":players}
            self.assertTrue(valid_match(match))
            self.assertFalse(valid_match({**match,"participants":players[:9]}))
            self.assertFalse(valid_match({**match,"queue_id":1700}))
            self.assertFalse(valid_match({**match,"game_type":"CUSTOM_GAME"}))

    def test_vi_live_like_low_win_rate_never_top_tier(self):
        # Hypothetical balanced aggregate, not imported U.GG statistics.
        rows=[{"champion":"Vi","champion_id":254,"role":"JUNGLE","games":100000,"wins":49210},
              {"champion":"Other","champion_id":1,"role":"JUNGLE","games":100000,"wins":50790}]
        result=next(x for x in score_rows(rows) if x["champion"]=="Vi")
        self.assertNotIn(result["tier"],("S","A"))


    def test_demo_modes_are_nonnegative_and_distinct(self):
        for queue in (420,450,2400):
            rows=demo_tier_rows("ALL",queue)
            self.assertTrue(all(r["games"]>0 and 0<=r["wins"]<=r["games"] for r in rows))
            self.assertTrue(any(r["tier"]=="S" for r in score_rows(rows)))
        self.assertNotEqual(demo_tier_rows("ALL",450),demo_tier_rows("ALL",2400))
