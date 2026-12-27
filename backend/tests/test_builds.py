import unittest
import os
from unittest.mock import patch
import httpx
os.environ.setdefault("POSTGRES_USER","test")
os.environ.setdefault("POSTGRES_PASSWORD","test")
os.environ.setdefault("POSTGRES_DB","test")
from app.main import app
from app.builds import summarize,matchup_timelines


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

    def test_independent_rune_spell_denominators(self):
        perks={"styles":[{"description":"primaryStyle","style":8100,"selections":[{"perk":x} for x in (8112,8126,8138,8135)]},{"description":"subStyle","style":8200,"selections":[{"perk":x} for x in (8226,8210)]}],"statPerks":{"offense":5008,"flex":5008,"defense":5001}}
        matches=[{"id":"one","queue_id":420,"duration_seconds":1800,"participants":[{"champion":"Ahri","role":"MIDDLE","win":True,"items":[],"perks":perks,"summoner_spells":[4,14]}]},
                 {"id":"two","queue_id":420,"duration_seconds":1800,"participants":[{"champion":"Ahri","role":"MIDDLE","win":False,"items":[1001],"summoner_spells":[4,14]}]}]
        v=summarize(matches,"Ahri","MIDDLE")
        self.assertEqual(v['observations'],1);self.assertEqual(v['rune_observations'],1);self.assertEqual(v['spell_observations'],2)
        self.assertEqual(v['runes'][0]['win_rate'],100);self.assertEqual(v['spells'][0]['win_rate'],50)
        self.assertEqual(v['runes'][0]['share'],100)

    def test_matchup_requires_unique_opposing_same_role(self):
        def p(champion,team,role='MIDDLE',win=True,items=None):return {'champion':champion,'team_id':team,'role':role,'win':win,'items':items or [1001]}
        def m(mid,players):return {'id':mid,'queue_id':420,'duration_seconds':1800,'participants':players}
        one=m('one',[p('Ahri',100),p('Annie',200,win=False),p('Lux',100,'UTILITY')]);two=m('two',[p('Ahri',100,win=False),p('Lux',200)]);three=m('three',[p('Ahri',100),p('Annie',100),p('Annie',200)]);four=m('four',[p('Ahri',None),p('Annie',200)])
        results=summarize([one,two,three,four,one],'Ahri','MIDDLE','annie')
        self.assertEqual(results['observations'],1);self.assertEqual(results['matchup_observations'],1);self.assertEqual(results['matchup_win_rate'],100)
        self.assertEqual({x['champion']:x['games'] for x in results['opponents']},{'Annie':1,'Lux':1})
        fs=[(mid,[{'champion':'Ahri','role':'MIDDLE','win':True}]) for mid in ['one','two','three','four','missing']]
        filtered=matchup_timelines([one,two,three,four],fs,'Ahri','MIDDLE','annie')
        self.assertEqual([mid for mid,data in filtered if data],['one'])


class DemoBuildAPI(unittest.IsolatedAsyncioTestCase):
    async def test_demo_builds_labelled_and_sample_measured(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as c:
            with patch.dict(os.environ,{"GAME_PROVIDER":"demo"}):
                r=await c.get("/api/v1/lol/champions/builds?champion=Ahri&platform=ru&role=MIDDLE")
                self.assertEqual(r.status_code,200,r.text);v=r.json()
                self.assertEqual(v["source"],"demo");self.assertGreater(v["observations"],0)
                self.assertNotIn(3364,v["sets"][0]["item_ids"])
                match=await c.get('/api/v1/lol/champions/builds?champion=Ahri&platform=ru&role=MIDDLE&opponent=Annie')
                self.assertEqual(match.status_code,200);self.assertGreater(match.json()['matchup_observations'],0);self.assertGreater(match.json()['timeline']['timeline_matches'],0)
                empty=await c.get('/api/v1/lol/champions/builds?champion=Ahri&platform=ru&role=MIDDLE&opponent=Unknown')
                self.assertEqual(empty.json()['observations'],0);self.assertEqual(empty.json()['timeline']['timeline_matches'],0)
