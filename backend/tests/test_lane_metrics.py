import copy
import unittest
from app.lane_metrics import decode_lane,lane_stats,LANE_MIN_GAMES
from app.tier_engine import ROLES


def fixture(match_id="RU_3123",duration=1800):
    participants=[]
    mapping=[]
    frames={}
    for i in range(10):
        role=ROLES[i%5]
        pid=10-i  # Explicit mapping deliberately differs from archive order.
        puuid=f"fixture-{i}"
        participants.append({"puuid":puuid,"identity_visible":True,"team_id":100 if i<5 else 200,
            "role":role,"champion_id":100+i,"champion":f"Champion{i}","win":i<5})
        mapping.append({"participantId":pid,"puuid":puuid})
        frames[str(pid)]={"participantId":pid,"totalGold":6000 if i<5 else 5700,"xp":5000 if i<5 else 4800,
                          "minionsKilled":80 if i<5 else 70,"jungleMinionsKilled":10 if i<5 else 6}
    return ({"id":match_id,"queue_id":420,"duration_seconds":duration,"started_at":1760000000000,
             "game_version":"16.24.1","participants":participants},
            {"metadata":{"matchId":match_id},"info":{"participants":mapping,"frames":[
                {"timestamp":840000,"participantFrames":{}},{"timestamp":900100,"participantFrames":frames}]}})


class LaneTests(unittest.TestCase):
    def test_strict_opponents_slot_mapping_and_measure(self):
        match,timeline=fixture()
        rows=decode_lane(match,timeline)
        self.assertEqual(len(rows),10)
        blue=next(r for r in rows if r["slot"]==0)
        red=next(r for r in rows if r["slot"]==5)
        self.assertEqual(blue,{"slot":0,"opponent_slot":5,"gold_diff":300,"xp_diff":200,"cs_diff":14})
        self.assertEqual(red["gold_diff"],-300)
        self.assertEqual(sum(r["gold_diff"] for r in rows),0)
        self.assertEqual(sum(r["xp_diff"] for r in rows),0)

    def test_reject_short_wrong_queue_wrong_match_or_missing_frame(self):
        match,timeline=fixture(duration=899)
        self.assertEqual(decode_lane(match,timeline),[])
        match["duration_seconds"]=1800
        match["queue_id"]=450
        self.assertEqual(decode_lane(match,timeline),[])
        match["queue_id"]=420
        bad=copy.deepcopy(timeline);bad["metadata"]["matchId"]="RU_OTHER"
        self.assertEqual(decode_lane(match,bad),[])
        bad=copy.deepcopy(timeline);bad["info"]["frames"][-1]["timestamp"]=950000
        self.assertEqual(decode_lane(match,bad),[])
        bad=copy.deepcopy(timeline);bad["info"]["participants"][0]["participantId"]=bad["info"]["participants"][1]["participantId"]
        self.assertEqual(decode_lane(match,bad),[])

    def test_malformed_role_or_missing_fields_excludes_both_sides(self):
        match,timeline=fixture()
        del timeline["info"]["frames"][-1]["participantFrames"]["10"]["xp"]
        self.assertEqual(len(decode_lane(match,timeline)),8)
        match,timeline=fixture()
        match["participants"][1]["role"]=ROLES[0]
        self.assertEqual(len(decode_lane(match,timeline)),6)

    def test_sample_threshold_support_ties(self):
        self.assertIsNone(lane_stats(LANE_MIN_GAMES-1,15,0,500,40,20,"TOP")["lane_win_rate"])
        result=lane_stats(30,18,2,9000,6000,420,"TOP")
        self.assertEqual(result["lane_win_rate"],60.0)
        self.assertEqual(result["lane_gold_diff"],300)
        self.assertEqual(result["lane_ties"],2)
        self.assertIsNone(lane_stats(30,18,2,9000,6000,420,"UTILITY")["lane_cs_diff"])
