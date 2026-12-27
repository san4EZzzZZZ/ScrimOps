"""Real database persistence using isolated SQLite, without Riot or user data."""
from datetime import datetime, timezone, timedelta
import os
import unittest
from unittest.mock import patch

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("POSTGRES_USER", "test")
os.environ.setdefault("POSTGRES_PASSWORD", "test")
os.environ.setdefault("POSTGRES_DB", "test")

from app.main import app
from app.platform.models import Base, User, Session, Membership
from app.platform.db import get_db
from app.platform import auth

MARKER={"X-ScrimOps-Request":"1"}


class PlatformTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine=create_async_engine("sqlite+aiosqlite://",poolclass=StaticPool)
        self.sessions=async_sessionmaker(self.engine,expire_on_commit=False)
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async def override():
            async with self.sessions() as db:
                try: yield db
                finally: await db.rollback()
        app.dependency_overrides[get_db]=override
        auth._attempts.clear()
        self.clients=[]
        self.future=(datetime.now(timezone.utc)+timedelta(hours=2)).isoformat()

    async def asyncTearDown(self):
        for c in self.clients:await c.aclose()
        app.dependency_overrides.clear()
        await self.engine.dispose()

    async def client(self,name):
        c=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test",headers=MARKER)
        self.clients.append(c)
        r=await c.post("/api/v1/auth/register",json={"email":name+"@example.test","handle":name,"password":"a-test-password-123"})
        self.assertEqual(r.status_code,201,r.text)
        c.headers["X-CSRF-Token"]=r.json()["csrf"]
        return c,r.json()

    async def team(self,c,name,position="TOP"):
        r=await c.post("/api/v1/teams",json={"name":name,"platform":"ru","position":position})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()

    async def test_accounts_sessions_and_security(self):
        c,u=await self.client("Raven")
        self.assertEqual((await c.get("/api/v1/auth/me")).json()["id"],u["id"])
        async with self.sessions() as db:
            user=await db.get(User,u["id"])
            self.assertTrue(user.password_hash.startswith("$argon2id$"))
            self.assertNotIn("a-test-password",user.password_hash)
            session=await db.scalar(select(Session))
            self.assertNotEqual(session.token_hash,c.cookies.get(auth.COOKIE))
        r=await c.post("/api/v1/teams",json={"name":"Test","platform":"ru","position":"TOP"},headers={"X-CSRF-Token":"bad"})
        self.assertEqual(r.status_code,403)
        duplicate=await c.post("/api/v1/auth/register",json={"email":"raven@example.test","handle":"Other","password":"a-test-password-123"})
        self.assertEqual(duplicate.status_code,409)
        self.assertEqual((await c.post("/api/v1/auth/logout")).status_code,200)
        self.assertEqual((await c.get("/api/v1/auth/me")).status_code,401)
        r=await c.post("/api/v1/auth/login",json={"email":"raven@example.test","password":"wrong"})
        self.assertEqual(r.status_code,401)
        r=await c.post("/api/v1/auth/login",json={"email":"raven@example.test","password":"a-test-password-123"})
        self.assertEqual(r.status_code,200,r.text)

    async def test_listing_invite_and_roster_conflict(self):
        cap,cu=await self.client("Atlas")
        one,ou=await self.client("Raven")
        two,tu=await self.client("Flame")
        team=await self.team(cap,"Night Howl")
        for c in (one,two):
            r=await c.put("/api/v1/listings/me",json={"platform":"ru","position":"MIDDLE","riot_id":"Demo#RU1","rank":"Gold"})
            self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(len((await cap.get("/api/v1/listings?platform=ru&position=MIDDLE")).json()),2)
        path=f"/api/v1/teams/{team['id']}/invitations"
        self.assertEqual((await one.post(path,json={"user_id":tu["id"],"position":"MIDDLE"})).status_code,403)
        i1=(await cap.post(path,json={"user_id":ou["id"],"position":"MIDDLE"})).json()
        i2=(await cap.post(path,json={"user_id":tu["id"],"position":"MIDDLE"})).json()
        self.assertEqual((await two.post(f"/api/v1/invitations/{i1['id']}/answer",json={"accept":True})).status_code,404)
        endpoint=f"/api/v1/invitations/{i1['id']}/answer"
        self.assertEqual((await one.post(endpoint,json={"accept":True})).json()["status"],"accepted")
        self.assertEqual((await one.post(endpoint,json={"accept":True})).status_code,200)
        self.assertEqual((await two.post(f"/api/v1/invitations/{i2['id']}/answer",json={"accept":True})).status_code,409)
        roster=(await cap.get(f"/api/v1/teams/{team['id']}")).json()
        self.assertEqual(len(roster["roster"]),2)
        self.assertNotIn("MIDDLE",roster["open_positions"])
        self.assertTrue((await cap.get("/api/v1/notifications")).json())

    async def test_scrim_counter_booking_score_and_visibility(self):
        ca,_=await self.client("Atlas")
        cb,_=await self.client("Flame")
        cc,_=await self.client("Orion")
        a,b,c=await self.team(ca,"Night Howl"),await self.team(cb,"Ember"),await self.team(cc,"Solar")
        body={"team_id":a["id"],"opponent_id":b["id"],"best_of":3,"starts_at":self.future,"duration_minutes":90}
        r=await ca.post("/api/v1/scrims",json=body)
        self.assertEqual(r.status_code,201,r.text);s=r.json();path=f"/api/v1/scrims/{s['id']}"
        self.assertEqual((await cc.get("/api/v1/scrims")).json(),[])
        self.assertEqual((await ca.post(path+"/reply",json={"team_id":a["id"],"expected_version":1,"action":"accept"})).status_code,409)
        r=await cb.post(path+"/counter",json={"team_id":b["id"],"expected_version":1,"starts_at":self.future,"duration_minutes":120})
        self.assertEqual(r.status_code,200,r.text);s=r.json()
        self.assertEqual(len(s["proposals"]),2)
        self.assertEqual((await ca.post(path+"/reply",json={"team_id":a["id"],"expected_version":1,"action":"accept"})).status_code,409)
        r=await ca.post(path+"/reply",json={"team_id":a["id"],"expected_version":2,"action":"accept"})
        self.assertEqual(r.status_code,200,r.text);s=r.json();self.assertEqual(s["status"],"confirmed")
        overlap=(await ca.post("/api/v1/scrims",json={**body,"opponent_id":c["id"]})).json()
        r=await cc.post(f"/api/v1/scrims/{overlap['id']}/reply",json={"team_id":c["id"],"expected_version":1,"action":"accept"})
        self.assertEqual(r.status_code,409,r.text)
        result_a={"team_id":a["id"],"expected_version":s["version"],"wins_for":2,"wins_against":1}
        self.assertEqual((await ca.post(path+"/reports",json=result_a)).status_code,409)
        with patch("app.platform.scrims.now",return_value=s["starts_at"]+1):
            self.assertEqual((await ca.post(path+"/reports",json={**result_a,"wins_against":2})).status_code,422)
            r=await ca.post(path+"/reports",json=result_a);self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()["status"],"reported")
            r=await cb.post(path+"/reports",json={"team_id":b["id"],"expected_version":r.json()["version"],"wins_for":1,"wins_against":2})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual((r.json()["status"],r.json()["score_a"],r.json()["score_b"]),("completed",2,1))
            self.assertEqual((await ca.post(path+"/reports",json=result_a)).status_code,200)

    async def test_tournament_bracket_advances_winner(self):
        ca,_=await self.client("Atlas");cb,_=await self.client("Flame")
        cc,_=await self.client("Orion");cd,_=await self.client("Nocturne")
        teams=[await self.team(c,n) for c,n in zip((ca,cb,cc,cd),("One","Two","Three","Four"))]
        r=await ca.post("/api/v1/tournaments",json={"name":"Учебный кубок","platform":"ru","capacity":4,"best_of":1,"starts_at":self.future})
        self.assertEqual(r.status_code,201,r.text);t=r.json();path=f"/api/v1/tournaments/{t['id']}"
        for cl,team in zip((ca,cb,cc,cd),teams):
            r=await cl.post(path+"/entries",json={"team_id":team["id"]})
            self.assertEqual(r.status_code,201,r.text)
        self.assertEqual((await cb.post(path+"/start")).status_code,403)
        r=await ca.post(path+"/start")
        self.assertEqual(r.status_code,200,r.text);t=r.json()
        self.assertEqual(len(t["matches"]),3)
        for match in [m for m in t["matches"] if m["round"]==1]:
            r=await ca.post(path+f"/matches/{match['id']}/score",json={"score_a":1,"score_b":0})
            self.assertEqual(r.status_code,200,r.text)
        final=next(m for m in r.json()["matches"] if m["round"]==2)
        self.assertIsNotNone(final["team_a"]);self.assertIsNotNone(final["team_b"])
        r=await ca.post(path+f"/matches/{final['id']}/score",json={"score_a":0,"score_b":1})
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()["status"],"completed")

    async def test_demo_profile_without_riot_or_database_cache(self):
        c=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test")
        self.clients.append(c)
        with patch.dict(os.environ,{"GAME_PROVIDER":"demo","RIOT_API_KEY":""}):
            r=await c.get("/api/v1/lol/players/Raven/RU1?platform=ru&count=3")
            self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()["source"],"demo");self.assertEqual(len(r.json()["matches"]),3)
            self.assertEqual((await c.get("/api/v1/lol/players/Unknown/RU1?platform=ru")).status_code,404)
            r=await c.post("/api/v1/lol/players/Raven/RU1/history?platform=ru")
            self.assertTrue(r.json()["complete"]);self.assertEqual(len(r.json()["matches"]),6)
            r=await c.get("/api/v1/lol/champions/tiers?platform=ru")
            self.assertEqual(r.json()["source"],"demo")
            self.assertEqual((await c.get("/api/v1/lol/players/suggestions?q=Ra&platform=ru")).json()[0]["game_name"],"Raven")

    async def test_incomplete_scores_become_dispute(self):
        ca,_=await self.client("North");cb,_=await self.client("Iris")
        a,b=await self.team(ca,"North team"),await self.team(cb,"Iris team")
        r=await ca.post("/api/v1/scrims",json={"team_id":a["id"],"opponent_id":b["id"],"best_of":3,"starts_at":self.future,"duration_minutes":60})
        s=r.json();path=f"/api/v1/scrims/{s['id']}"
        r=await cb.post(path+"/reply",json={"team_id":b["id"],"expected_version":1,"action":"accept"})
        self.assertEqual(r.status_code,200);s=r.json()
        with patch("app.platform.scrims.now",return_value=s["starts_at"]+1):
            r=await ca.post(path+"/reports",json={"team_id":a["id"],"expected_version":s["version"],"wins_for":2,"wins_against":1})
            r=await cb.post(path+"/reports",json={"team_id":b["id"],"expected_version":r.json()["version"],"wins_for":2,"wins_against":1})
            self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()["status"],"disputed")
            self.assertIsNone(r.json()["score_a"]);self.assertEqual(len(r.json()["reports"]),2)

    async def test_application_approval_and_membership_management(self):
        cap,cu=await self.client("Captain");other,ou=await self.client("Recruit")
        team=await self.team(cap,"Demo recruits")
        path=f"/api/v1/teams/{team['id']}"
        r=await other.post(path+"/applications",json={"position":"MIDDLE","note":"Хочу тренироваться"})
        self.assertEqual(r.status_code,201,r.text);app_id=r.json()["id"]
        self.assertEqual((await other.post("/api/v1/applications/"+app_id+"/answer",json={"accept":True})).status_code,403)
        r=await cap.post("/api/v1/applications/"+app_id+"/answer",json={"accept":True})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual((await cap.get(path)).json()["roster"][1]["user"]["id"],ou["id"])
        self.assertEqual((await cap.delete(path+"/members/"+cu["id"])).status_code,409)
        self.assertEqual((await other.post(path+"/leave")).status_code,200)
        self.assertIn("MIDDLE",(await cap.get(path)).json()["open_positions"])
        r=await other.post(path+"/applications",json={"position":"MIDDLE"})
        self.assertEqual(r.status_code,201,r.text)
        await cap.post("/api/v1/applications/"+r.json()["id"]+"/answer",json={"accept":True})
        r=await cap.delete(path+"/members/"+ou["id"])
        self.assertEqual(r.status_code,200,r.text)
        self.assertIn("MIDDLE",r.json()["open_positions"])

    async def test_reschedule_keeps_old_booking_until_confirmation(self):
        ca,_=await self.client("ShiftA");cb,_=await self.client("ShiftB");cc,_=await self.client("ShiftC")
        a,b,c=await self.team(ca,"Shift one"),await self.team(cb,"Shift two"),await self.team(cc,"Shift three")
        body={"team_id":a["id"],"opponent_id":b["id"],"starts_at":self.future,"duration_minutes":60,"best_of":1}
        r=await ca.post("/api/v1/scrims",json=body);s=r.json();path=f"/api/v1/scrims/{s['id']}"
        s=(await cb.post(path+"/reply",json={"team_id":b["id"],"expected_version":1,"action":"accept"})).json();old=s["starts_at"]
        later=(datetime.fromisoformat(self.future)+timedelta(hours=3)).isoformat()
        r=await ca.post(path+"/counter",json={"team_id":a["id"],"expected_version":s["version"],"starts_at":later,"duration_minutes":60})
        self.assertEqual(r.status_code,200,r.text);s=r.json()
        self.assertEqual(s["starts_at"],old);self.assertIsNotNone(s["reschedule"])
        overlap=(await ca.post("/api/v1/scrims",json={**body,"opponent_id":c["id"]})).json()
        r=await cc.post(f"/api/v1/scrims/{overlap['id']}/reply",json={"team_id":c["id"],"expected_version":1,"action":"accept"})
        self.assertEqual(r.status_code,409)
        r=await cb.post(path+"/reply",json={"team_id":b["id"],"expected_version":s["version"],"action":"decline"})
        self.assertEqual(r.status_code,200,r.text);s=r.json()
        self.assertEqual(s["starts_at"],old);self.assertIsNone(s["reschedule"])
        s=(await ca.post(path+"/counter",json={"team_id":a["id"],"expected_version":s["version"],"starts_at":later,"duration_minutes":60})).json()
        r=await cb.post(path+"/reply",json={"team_id":b["id"],"expected_version":s["version"],"action":"accept"})
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()["starts_at"],old+3*3600)
        self.assertIsNone(r.json()["reschedule"])
        r=await cc.post(f"/api/v1/scrims/{overlap['id']}/reply",json={"team_id":c["id"],"expected_version":1,"action":"accept"})
        self.assertEqual(r.status_code,200,r.text)

    async def test_training_goals_are_private_and_persistent(self):
        ca,_=await self.client("PrivateA");cb,_=await self.client("PrivateB")
        r=await ca.post("/api/v1/training",json={"kind":"goal","title":"Фарм на миде","player_ref":"Raven#RU1","minute":15})
        self.assertEqual(r.status_code,201,r.text);id=r.json()["id"]
        self.assertEqual((await cb.get("/api/v1/training")).json(),[])
        self.assertEqual((await cb.patch(f"/api/v1/training/{id}",json={"completed":True})).status_code,404)
        self.assertEqual((await ca.patch(f"/api/v1/training/{id}",json={"completed":True})).json()["completed"],True)
        self.assertTrue((await ca.get("/api/v1/training")).json()[0]["completed"])
        self.assertEqual((await cb.delete(f"/api/v1/training/{id}")).status_code,404)
        self.assertEqual((await ca.delete(f"/api/v1/training/{id}")).status_code,200)
