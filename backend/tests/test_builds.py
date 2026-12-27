import unittest
import os
from unittest.mock import patch
import httpx
os.environ.setdefault("POSTGRES_USER","test")
os.environ.setdefault("POSTGRES_PASSWORD","test")
os.environ.setdefault("POSTGRES_DB","test")
from app.main import app
from app.builds import summarize


class BuildsTests(unittest.TestCase):
    def test_final_set_dedup_and_excludes_trinket(self):
        match={"id":"one","queue_id":420,"duration_seconds":1800,"participants":[
            {"champion":"Ahri","role":"MIDDLE","win":True,"items":[1001,2003,1001,0,0,0,3364]},
            {"champion":"Ahri","role":"UTILITY","win":False,"items":[1001,0,0,0,0,0,3364]}]}
        s=summarize([match,match],"ahri","MIDDLE")
        self.assertEqual(s["observations"],1);self.assertEqual(s["matches_analyzed"],1)
        self.assertEqual(s["sets"][0]["item_ids"],[1001,2003])
        self.assertEqual(s["sets"][0]["win_rate"],100)
        self.assertNotIn(3364,[i["item_id"] for i in s["items"]])


class DemoBuildAPI(unittest.IsolatedAsyncioTestCase):
    async def test_demo_builds_labelled_and_sample_measured(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as c:
            with patch.dict(os.environ,{"GAME_PROVIDER":"demo"}):
                r=await c.get("/api/v1/lol/champions/builds?champion=Ahri&platform=ru&role=MIDDLE")
                self.assertEqual(r.status_code,200,r.text);v=r.json()
                self.assertEqual(v["source"],"demo");self.assertGreater(v["observations"],0)
                self.assertNotIn(3364,v["sets"][0]["item_ids"])
