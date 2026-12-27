import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.lol import Platform, match_player_ids, player_profile


class CatalogTests(unittest.IsolatedAsyncioTestCase):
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
    async def test_players_are_saved_before_a_later_match_fails(self, riot_get, save_players, read_cached_profile):
        riot_get.side_effect = [
            {"puuid": "abc", "gameName": "Alice", "tagLine": "RU"},
            {"summonerLevel": 1}, [], ["one", "two"],
            {"info": {"participants": [
                {"puuid": "abc", "riotIdGameName": "Alice", "riotIdTagline": "RU"},
                {"puuid": "def", "riotIdGameName": "Bob", "riotIdTagline": "RU"},
            ]}},
            HTTPException(429, "limit"),
        ]
        with self.assertRaises(HTTPException):
            await player_profile("Alice", "RU", Platform.ru, 2)
        self.assertEqual(save_players.await_count, 2)
        self.assertEqual(save_players.await_args_list[1].args, ({("Alice", "RU"), ("Bob", "RU")}, "ru"))

    @patch("app.lol.riot_get", new_callable=AsyncMock)
    @patch("app.lol.read_cached_profile", new_callable=AsyncMock)
    async def test_cached_profile_does_not_call_riot(self, read_cached_profile, riot_get):
        read_cached_profile.return_value = {"game_name": "Alice", "from_cache": True}
        result = await player_profile("Alice", "RU", Platform.ru, 2)
        self.assertTrue(result["from_cache"])
        riot_get.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
