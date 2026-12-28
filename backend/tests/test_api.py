import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

os.environ.setdefault("POSTGRES_USER", "test")
os.environ.setdefault("POSTGRES_PASSWORD", "test")
os.environ.setdefault("POSTGRES_DB", "test")

from app.main import app


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_health(self):
        response = await self.client.get("/health")
        self.assertEqual(response.json(), {"status": "ok"})

    @patch.dict(os.environ, {"RIOT_API_KEY": ""})
    async def test_missing_key(self):
        response = await self.client.get("/api/v1/players/Faker/KR1")
        self.assertEqual(response.status_code, 503)

    @patch.dict(os.environ, {"RIOT_API_KEY": "test-secret"})
    @patch("app.main.require_visible",new_callable=AsyncMock)
    @patch("app.riot_gate.wait_for_slot",new_callable=AsyncMock)
    @patch("app.riot_gate.observe_limits",new_callable=AsyncMock)
    @patch("app.riot_gate.record_retry",new_callable=AsyncMock)
    @patch("app.main.httpx.AsyncClient")
    async def test_player_lookup(self, client_class, retry, observe, gate, visible):
        fake_client = client_class.return_value.__aenter__.return_value
        fake_client.get = AsyncMock(return_value=httpx.Response(200, json={
            "puuid": "example", "gameName": "Faker", "tagLine": "KR1"
        }))
        response = await self.client.get("/api/v1/players/Faker/KR1?region=asia")
        self.assertEqual(response.json(), {
            "puuid": "example", "game_name": "Faker", "tag_line": "KR1"
        })
        self.assertEqual(client_class.call_args.kwargs["headers"], {"X-Riot-Token": "test-secret"})
        gate.assert_awaited_once()
        self.assertTrue(fake_client.get.await_args.args[0].startswith("https://asia.api.riotgames.com/"))

    @patch.dict(os.environ, {"RIOT_API_KEY": "test-secret"})
    @patch("app.main.require_visible",new_callable=AsyncMock)
    @patch("app.riot_gate.wait_for_slot",new_callable=AsyncMock)
    @patch("app.riot_gate.observe_limits",new_callable=AsyncMock)
    @patch("app.riot_gate.record_retry",new_callable=AsyncMock)
    @patch("app.main.httpx.AsyncClient")
    async def test_riot_errors_are_handled(self, client_class, retry, observe, gate, visible):
        fake_client = client_class.return_value.__aenter__.return_value
        for upstream, expected in [(404, 404), (403, 502), (429, 429), (500, 502)]:
            with self.subTest(upstream=upstream):
                fake_client.get = AsyncMock(return_value=httpx.Response(upstream))
                response = await self.client.get("/api/v1/players/Faker/KR1")
                self.assertEqual(response.status_code, expected)
                self.assertNotIn("test-secret", response.text)

    async def test_invalid_region_is_rejected(self):
        response = await self.client.get("/api/v1/players/Faker/KR1?region=invalid")
        self.assertEqual(response.status_code, 422)
