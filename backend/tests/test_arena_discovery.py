import unittest
from app.arena_discovery import decode_arena

def sample(owner="seed",size=2,teams=8,queue=1710):
    return {"queueId":queue,"gameMode":"CHERRY","gameType":"MATCHED_GAME","gameDuration":1250,
            "gameStartTimestamp":1760000000000,"gameVersion":"16.24.1","platformId":"RU",
            "participants":[{"puuid":owner if i==0 else f"P{i}",
                "championId":i+1,"championName":f"C{i}","playerSubteamId":i//size+1,
                "subteamPlacement":i//size+1,"riotIdGameName":f"Player{i}","riotIdTagline":"TAG",
                "item0":3000,"playerAugment1":9999} for i in range(size*teams)]}

class ArenaDecode(unittest.TestCase):
    def test_valid_results_are_anonymous_placements_not_items_or_augments(self):
        for size,teams,queue in [(2,4,1700),(2,8,1710),(3,6,1710)]:
            data=decode_arena(sample(size=size,teams=teams,queue=queue),queue,"ru","seed")
            self.assertEqual((data["team_size"],data["team_count"]),(size,teams))
            self.assertEqual(len(data["placements"]),size*teams)
            self.assertEqual(set(data["placements"][0]),{"champion_id","champion","placement"})
            self.assertNotIn("seed",str(data))
            self.assertTrue(data["subject_digests"])
    def test_denies_unknown_formats_and_wrong_shard(self):
        for alter in [{"queueId":2400},{"gameMode":"ARAM"},{"platformId":"EUW1"},{"gameType":"CUSTOM_GAME"},
                      {"gameDuration":180},{"gameVersion":None}]:
            self.assertIsNone(decode_arena({**sample(),**alter},1710,"ru","seed"))
        self.assertIsNone(decode_arena(sample(),1710,"ru","absent"))
        m=sample();m["participants"][1]["subteamPlacement"]=5
        self.assertIsNone(decode_arena(m,1710,"ru","seed"))
        m=sample();m["participants"][1]["puuid"]="seed"
        self.assertIsNone(decode_arena(m,1710,"ru","seed"))
