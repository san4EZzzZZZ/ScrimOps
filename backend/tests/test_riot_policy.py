"""Regression tests for Riot public-launch and private-data policy."""
import os
import unittest
from unittest.mock import patch, AsyncMock
import httpx
os.environ.setdefault("POSTGRES_USER","test")
os.environ.setdefault("POSTGRES_PASSWORD","test")
os.environ.setdefault("POSTGRES_DB","test")
from app.main import app
from app.riot_policy import public_match,public_profile,deployment_errors
from app.riot_erasure import fingerprints,document_fingerprints
from app.riot_gate import observed_cooldown, interval_seconds

class PolicyTests(unittest.IsolatedAsyncioTestCase):
    def test_match_allowlist_and_redaction(self):
        for queue in (0,1700,None,9999):
            self.assertFalse(public_match({"queueId":queue,"gameDuration":1800}))
        self.assertFalse(public_match({"queueId":420,"gameType":"CUSTOM_GAME","gameDuration":1800}))
        self.assertFalse(public_match({"queueId":420,"gameDuration":0}))
        self.assertTrue(public_match({"queueId":420,"gameDuration":1800}))
        result=public_profile({"matches":[
            {"id":"custom","queue_id":0},
            {"id":"valid","queue_id":420,"player_puuid":"owner","participants":[
                {"puuid":"owner","game_name":"Old Name","tag_line":"OLD"},
                {"puuid":"other","game_name":"Historic Other","tag_line":"OLD"},
                {"puuid":"hidden","game_name":None,"tag_line":None}]},
            {"id":"hidden-owner","queue_id":420,"player_puuid":"hidden","participants":[{"puuid":"hidden"}]}
        ]})
        self.assertEqual([x["id"] for x in result["matches"]],["valid"])
        self.assertNotIn("Old Name",str(result));self.assertNotIn("Historic Other",str(result))
        self.assertNotIn("hidden",str(result));self.assertIsNone(result["matches"][0]["participants"][1]["puuid"])

    def test_cooldown_and_development_floor(self):
        self.assertEqual(observed_cooldown(httpx.Headers({"X-App-Rate-Limit":"20:1,100:120","X-App-Rate-Limit-Count":"1:1,100:120"})),120)
        self.assertEqual(observed_cooldown(httpx.Headers({"X-Method-Rate-Limit":"oops"})),0)
        with patch.dict(os.environ,{"RIOT_SHARED_INTERVAL_SECONDS":"0.05"}):
            self.assertGreaterEqual(interval_seconds(),1.3)

    def test_endpoint_labels_and_header_spacing(self):
        from app.riot_gate import method_label,limit_spacing,limit_type
        self.assertEqual(method_label("/lol/match/v5/matches/by-puuid/private/ids?queue=420"),"match_list")
        self.assertEqual(method_label("/lol/match/v5/matches/RU_private/timeline"),"match_timeline")
        self.assertEqual(method_label("/lol/match/v5/matches/RU_private"),"match_detail")
        self.assertEqual(method_label("/unknown/private"),"other")
        self.assertEqual(limit_type(httpx.Headers({"X-Rate-Limit-Type":"METHOD"})),"method")
        self.assertEqual(limit_type(httpx.Headers({"X-Rate-Limit-Type":"private"})),"unknown")
        self.assertAlmostEqual(limit_spacing(httpx.Headers({"X-Method-Rate-Limit":"30:60,10:1"}),"X-Method-Rate-Limit"),2.1)
        self.assertEqual(limit_spacing(httpx.Headers({"X-Method-Rate-Limit":"0:60"}),"X-Method-Rate-Limit"),0)

    def test_fingerprints_do_not_reveal_raw_values(self):
        keys=fingerprints("private-id","Test","TAG")
        self.assertEqual(len(keys),2);self.assertEqual(keys,document_fingerprints({"participants":[{"puuid":"private-id","riotIdGameName":"test","riotIdTagline":"tag"}]}))
        self.assertNotIn("private-id",str(keys))

    async def test_public_launch_blocked_until_approval(self):
        with patch.dict(os.environ,{"SCRIMOPS_ACCESS":"public","GAME_PROVIDER":"riot","RIOT_KEY_KIND":"personal","RIOT_PRODUCT_APPROVED":"0","RIOT_API_KEY":"fake","COOKIE_SECURE":"0"},clear=False):
            self.assertTrue(deployment_errors())
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
                self.assertEqual((await client.get("/api/v1/lol/players/Test/TAG")).status_code,503)
        with patch.dict(os.environ,{"SCRIMOPS_ACCESS":"public","GAME_PROVIDER":"riot","RIOT_KEY_KIND":"production","RIOT_PRODUCT_APPROVED":"1","RIOT_API_KEY":"fake","COOKIE_SECURE":"1","PUBLIC_BASE_URL":"https://example.test","DATA_CONTROLLER":"Test operator","PRIVACY_CONTACT":"privacy@example.test","RIOT_PROCESSING_DISABLED":"0"},clear=False):
            self.assertEqual(deployment_errors(),[])
        with patch.dict(os.environ,{"SCRIMOPS_ACCESS":"public","GAME_PROVIDER":"demo","PUBLIC_DEMO_ISOLATED":"0"},clear=False):
            self.assertTrue(deployment_errors())

    async def test_personal_loopback_only_and_cross_site_block(self):
        env={"SCRIMOPS_ACCESS":"private","GAME_PROVIDER":"riot","RIOT_KEY_KIND":"personal","PUBLIC_BASE_URL":"http://localhost:5173","RIOT_API_KEY":"fake","RIOT_PROCESSING_DISABLED":"0"}
        with patch.dict(os.environ,env):
            self.assertEqual(deployment_errors(),[])
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://api:8000") as client:
                self.assertEqual((await client.get("/health")).status_code,200)
                self.assertEqual((await client.get("/health",headers={"Origin":"http://localhost:5173"})).status_code,200)
                for headers in ({"Host":"public.example"},{"Origin":"https://public.example"},{"X-Forwarded-Host":"public.example"},{"X-Forwarded-For":"203.0.113.1"},{"Sec-Fetch-Site":"cross-site"}):
                    self.assertEqual((await client.get("/health",headers=headers)).status_code,403)
            with patch.dict(os.environ,{"PUBLIC_BASE_URL":"https://public.example"}):
                self.assertTrue(deployment_errors())
            with patch.dict(os.environ,{"SCRIMOPS_ACCESS":"public"}):
                self.assertTrue(deployment_errors())

    def test_explicit_hidden_identity_beats_legacy_names(self):
        from app.riot_policy import stored_identity_visible
        self.assertFalse(stored_identity_visible({"identity_visible":False,"game_name":"Old","tag_line":"TAG"}))
        self.assertFalse(stored_identity_visible({"puuid":"hidden"}))
        self.assertTrue(stored_identity_visible({"identity_visible":True}))
        self.assertTrue(stored_identity_visible({"game_name":"Visible","tag_line":"TAG"}))

    def test_personal_live_tournaments_require_authorized_operator(self):
        from app.platform.tournaments import guard_live_event
        from fastapi import HTTPException
        from types import SimpleNamespace
        with patch.dict(os.environ,{"GAME_PROVIDER":"riot","SCRIMOPS_ACCESS":"private","RIOT_KEY_KIND":"personal","RIOT_TOURNAMENTS_AUTHORIZED":"0"}):
            with self.assertRaises(HTTPException):guard_live_event(SimpleNamespace(is_admin=True))
            with patch.dict(os.environ,{"RIOT_TOURNAMENTS_AUTHORIZED":"1"}):
                with self.assertRaises(HTTPException):guard_live_event(SimpleNamespace(is_admin=False))
                guard_live_event(SimpleNamespace(is_admin=True))
        with patch.dict(os.environ,{"GAME_PROVIDER":"demo","RIOT_KEY_KIND":"personal"}):
            guard_live_event(SimpleNamespace(is_admin=False))

    @patch("app.lol.restart_history",new_callable=AsyncMock)
    @patch("app.lol.require_visible",new_callable=AsyncMock)
    @patch("app.lol.is_suppressed",new_callable=AsyncMock,return_value=False)
    @patch("app.lol.save_players",new_callable=AsyncMock)
    @patch("app.lol.save_profile_cache",new_callable=AsyncMock,return_value=None)
    @patch("app.lol.riot_get",new_callable=AsyncMock)
    async def test_profile_never_stores_custom_or_publishes_old_id(self,get,save_cache,save_players,blocked,visible,restart):
        base={"gameDuration":1800,"participants":[{"puuid":"subject","riotIdGameName":"OldName","riotIdTagline":"OLD"}]}
        get.side_effect=[{"puuid":"subject","gameName":"Current","tagLine":"NOW"},{},[],["RU_1","RU_2","RU_3"],
                         {"info":{**base,"queueId":0}},
                         {"info":{**base,"queueId":1700}},
                         {"info":{**base,"queueId":420}}]
        from app.lol import player_profile,Platform
        with patch.dict(os.environ,{"GAME_PROVIDER":"riot","RIOT_API_KEY":"fake"}):
            data=await player_profile("Current","NOW",Platform.ru,3,True)
        self.assertEqual([m["id"] for m in data["matches"]],["RU_3"])
        self.assertEqual(data["game_name"],"Current")
        self.assertNotIn("OldName",str(data));self.assertNotIn("OldName",str(save_cache.await_args))
