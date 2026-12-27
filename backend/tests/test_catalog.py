import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.lol import Platform, match_player_ids, player_profile


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for name in ("require_visible","is_suppressed"):
            patcher=patch("app.lol."+name,new_callable=AsyncMock,return_value=False)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_collects_only_complete_ids_and_deduplicates(self):
        participants = [
            {"riotIdGameName": "Alice", "riotIdTagline": "EUW"},
            {"riotIdGameName": "Alice", "riotIdTagline": "EUW"},
            {"riotIdGameName": "Bob", "riotIdTagline": "RU"},
            {"riotIdGameName": "Missing"},
            {"riotIdGameName": "", "riotIdTagline": "RU"},
        ]
        self.assertEqual(match_player_ids(participants), {("Alice", "EUW"), ("Bob", "RU")})

    @patch.dict("os.environ", {"RIOT_API_KEY": "fake"})
    @patch("app.lol.read_cached_profile", new_callable=AsyncMock, return_value=None)
    @patch("app.lol.save_players", new_callable=AsyncMock)
    @patch("app.lol.riot_get", new_callable=AsyncMock)
    async def test_only_explicit_account_saved_before_later_match_fails(self, riot_get, save_players, read_cached_profile):
        riot_get.side_effect = [
            {"puuid": "abc", "gameName": "Alice", "tagLine": "RU"},
            {"summonerLevel": 1}, [], ["one", "two"],
            {"info": {"queueId":420,"gameDuration":1800,"participants": [
                {"puuid": "abc", "riotIdGameName": "Alice", "riotIdTagline": "RU"},
                {"puuid": "def", "riotIdGameName": "Bob", "riotIdTagline": "RU"},
            ]}},
            HTTPException(429, "limit"),
        ]
        with self.assertRaises(HTTPException):
            await player_profile("Alice", "RU", Platform.ru, 2)
        self.assertEqual(save_players.await_count, 1)
        self.assertEqual(save_players.await_args_list[0].args, ({("Alice", "RU")}, "ru"))

    @patch.dict("os.environ", {"RIOT_API_KEY":"fake"})
    @patch("app.lol.riot_get", new_callable=AsyncMock)
    @patch("app.lol.read_cached_profile", new_callable=AsyncMock)
    async def test_cached_profile_checks_current_riot_id(self, read_cached_profile, riot_get):
        read_cached_profile.return_value = {"game_name": "Alice", "puuid":"abc","from_cache": True}
        riot_get.return_value={"gameName":"Alice","tagLine":"RU","puuid":"abc"}
        result = await player_profile("Alice", "RU", Platform.ru, 2)
        self.assertTrue(result["from_cache"])
        riot_get.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
