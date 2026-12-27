"""Timeline arithmetic and demo/live boundary without actual Riot requests."""
import os
import unittest
from unittest.mock import patch, AsyncMock
import httpx
os.environ.setdefault("POSTGRES_USER","test")
os.environ.setdefault("POSTGRES_PASSWORD","test")
os.environ.setdefault("POSTGRES_DB","test")
from app.main import app
from app.analytics import make_timeline
from app import demo


def roster():
    return [{"participantId":i,"teamId":100 if i<6 else 200,"puuid":f"player{i}",
             "teamPosition":("TOP","JUNGLE","MIDDLE","BOTTOM","UTILITY")[(i-1)%5],
             "kills":2,"assists":3} for i in range(1,11)]


class TimelineArithmetic(unittest.TestCase):
    def test_15_minute_comparison_and_orientation(self):
        data={str(i):{"totalGold":1000 if i<6 else 900,"minionsKilled":100 if i<6 else 90} for i in range(1,11)}
        frames=[{"timestamp":900000,"participantFrames":data},{"timestamp":960000,"participantFrames":data}]
        value=make_timeline("RU_1",roster(),frames,"player3","riot")
        self.assertEqual(value["checkpoint"]["timestamp_seconds"],900)
        self.assertEqual(value["checkpoint"]["gold_diff"],500)
        self.assertEqual(value["checkpoint"]["cs_diff"],10)
        self.assertEqual(value["kill_participation"],50.0)
        reverse=make_timeline("RU_1",roster(),frames,"player8","riot")
        self.assertEqual(reverse["checkpoint"]["gold_diff"],-500)
        self.assertEqual(reverse["checkpoint"]["cs_diff"],-10)

    def test_missing_and_stale_data_not_zero(self):
        data={str(i):{"totalGold":1000,"minionsKilled":20} for i in range(1,11)}
        data["5"].pop("totalGold")
        value=make_timeline("RU_1",roster(),[{"timestamp":900000,"participantFrames":data}],"player1","riot")
        self.assertEqual(value["points"],[])
        self.assertIsNone(value["checkpoint"])


class TimelineAPI(unittest.IsolatedAsyncioTestCase):
    async def test_demo_is_labelled_and_unknown_rejected(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
            with patch.dict(os.environ,{"GAME_PROVIDER":"demo","RIOT_API_KEY":""}):
                match=demo.matches(demo.player("Raven","RU1"))[0]
                r=await client.get(f"/api/v1/lol/matches/{match['id']}/timeline",params={"platform":"ru","player_puuid":"demo-raven"})
                self.assertEqual(r.status_code,200,r.text);v=r.json()
                self.assertEqual(v["source"],"demo");self.assertIsNotNone(v["checkpoint"])
                self.assertGreater(len(v["points"]),20)
                self.assertEqual((await client.get("/api/v1/lol/matches/invalid/timeline")).status_code,404)

    @patch("app.lol.riot_get",new_callable=AsyncMock)
    async def test_custom_match_not_allowed_or_fetched(self,mock):
        mock.return_value={"info":{"queueId":0,"participants":roster()}}
        with patch.dict(os.environ,{"GAME_PROVIDER":"riot","RIOT_API_KEY":"test-secret"}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
                r=await client.get("/api/v1/lol/matches/RU_1/timeline",params={"platform":"ru"})
                self.assertEqual(r.status_code,403);self.assertEqual(mock.await_count,1)
                r=await client.get("/api/v1/lol/matches/EUW1_1/timeline",params={"platform":"ru"})
                self.assertEqual(r.status_code,422)
