"""Real database persistence using isolated SQLite, without Riot or user data."""
from datetime import datetime, timezone, timedelta
import asyncio
from uuid import uuid4
import os
import unittest
from unittest.mock import patch

import httpx
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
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
        pg_url=os.getenv("SCRIMOPS_TEST_POSTGRES_URL")
        self.admin=None
        if pg_url:
            parsed=make_url(pg_url)
            if parsed.host not in ("localhost","127.0.0.1") or not (parsed.database or "").startswith("scrimops_test"):
                raise RuntimeError("Integration tests require an isolated localhost scrimops_test database")
            self.schema="scrimops_test_"+uuid4().hex
            self.admin=create_async_engine(pg_url)
            async with self.admin.begin() as conn:
                await conn.execute(text(f'CREATE SCHEMA "{self.schema}"'))
            self.engine=create_async_engine(pg_url,connect_args={"server_settings":{"search_path":self.schema}})
        else:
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
        if self.admin is not None:
            # Only the uniquely named schema created by this test instance.
            async with self.admin.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA "{self.schema}" CASCADE'))
            await self.admin.dispose()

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

    async def test_shared_riot_gate_and_retry_cooldown(self):
        if not self.admin:self.skipTest("PostgreSQL shared pacing integration")
        from app.riot_gate import reserve_slot,record_retry,wait_for_slot,GateBusy,retry_seconds
        from app import lol
        from unittest.mock import AsyncMock
        first=await asyncio.gather(*[reserve_slot(self.sessions,spacing=2) for _ in range(5)])
        self.assertEqual(sum(v==0 for v in first),1)
        self.assertTrue(all(v>=0 for v in first))
        await record_retry(self.sessions,'8');self.assertGreater(await reserve_slot(self.sessions),6)
        await record_retry(self.sessions,'1');self.assertGreater(await reserve_slot(self.sessions),6)
        with self.assertRaises(GateBusy):await wait_for_slot(self.sessions,max_wait=0)
        async with self.sessions.begin() as db:await db.execute(text('UPDATE riot_shared_gate SET next_at=0,cooldown_until=0'))
        client=AsyncMock();client.get.return_value=httpx.Response(429,headers={'Retry-After':'4'})
        with patch.object(lol,'SessionLocal',self.sessions):
            with self.assertRaises(Exception) as err:await lol.riot_get(client,'europe','/synthetic')
            self.assertEqual(err.exception.status_code,429);self.assertEqual(err.exception.headers['Retry-After'],'4')
        self.assertGreater(await reserve_slot(self.sessions,host="europe"),2);self.assertEqual(retry_seconds('bad'),30)
        self.assertEqual(await reserve_slot(self.sessions,host="americas"),0)
        self.assertGreater(await reserve_slot(self.sessions,host="euw1"),2)
        self.assertEqual(client.get.await_count,1)

    async def test_learned_method_pacing_preserves_regional_cooldown(self):
        if not self.admin:self.skipTest("PostgreSQL method pacing integration")
        from app.riot_gate import reserve_slot,observe_limits,pace_diagnostics
        method="match_detail"
        self.assertEqual(await reserve_slot(self.sessions,spacing=0.01,host="europe",method=method),0)
        await observe_limits(self.sessions,httpx.Headers({"X-Method-Rate-Limit":"30:60","X-Method-Rate-Limit-Count":"1:60","X-App-Rate-Limit":"100:120"}),host="europe",method=method,status=200)
        self.assertGreater(await reserve_slot(self.sessions,spacing=0.01,host="ru",method=method),1.7)
        self.assertGreater(await reserve_slot(self.sessions,spacing=0.01,host="ru",method="match_list"),0.9)
        self.assertEqual(await reserve_slot(self.sessions,spacing=0.01,host="asia",method=method),0)
        await observe_limits(self.sessions,httpx.Headers({"X-Rate-Limit-Type":"method","Retry-After":"4"}),host="europe",method=method,status=429)
        self.assertGreater(await reserve_slot(self.sessions,spacing=0.01,host="ru",method="match_list"),3)
        async with self.sessions() as db:
            d={row["method"]:row for row in await pace_diagnostics(db,"ru")}
        self.assertEqual(d[method]["responses"],2)
        self.assertEqual(d[method]["http_429"],1)
        self.assertEqual(d[method]["last_limit_type"],"method")
        self.assertEqual(d[method]["retry_after"],4)
        self.assertGreater(d[method]["spacing_seconds"],2.1)
        self.assertAlmostEqual(d["application"]["spacing_seconds"],1.26)
        await observe_limits(self.sessions,httpx.Headers({"X-Rate-Limit-Type":"application","Retry-After":"5"}),host="europe",method=method,status=429)
        async with self.sessions() as db:
            d2={row["method"]:row for row in await pace_diagnostics(db,"ru")}
        self.assertEqual(d2[method]["spacing_seconds"],d[method]["spacing_seconds"])
        self.assertGreater(d2["application"]["spacing_seconds"],d["application"]["spacing_seconds"])
        self.assertGreater(await reserve_slot(self.sessions,spacing=0.01,host="ru",method="match_list"),4)

    async def test_method_recovery_keeps_confirmed_floor_and_shared_cooldown(self):
        if not self.admin:self.skipTest("PostgreSQL pacing recovery integration")
        from app.riot_gate import reserve_slot,observe_limits,pace_diagnostics
        method="match_detail"
        await reserve_slot(self.sessions,spacing=0.01,host="europe",method=method)
        async with self.sessions.begin() as db:
            await db.execute(text("""UPDATE riot_method_pace SET spacing=10,advertised_spacing=2.1,
                clean_successes=119,last_pressure_at=EXTRACT(EPOCH FROM clock_timestamp())-7200,
                last_recovery_at=EXTRACT(EPOCH FROM clock_timestamp())-7200,last_limit_type='unknown'
                WHERE region='europe' AND method=:m"""), {"m":method})
        headers=httpx.Headers({"X-App-Rate-Limit":"100:120","X-Method-Rate-Limit":"30:60"})
        await observe_limits(self.sessions,headers,host="europe",method=method,status=200)
        async with self.sessions() as db:
            d={row["method"]:row for row in await pace_diagnostics(db,"ru")}
        self.assertEqual(d[method]["spacing_seconds"],9)
        self.assertEqual(d[method]["advertised_spacing_seconds"],2.1)
        self.assertEqual(d[method]["clean_successes"],0)
        self.assertLess(d[method]["last_recovery_seconds_ago"],5)
        await observe_limits(self.sessions,httpx.Headers({"Retry-After":"6"}),host="europe",method=method,status=429)
        self.assertGreater(await reserve_slot(self.sessions,spacing=0.01,host="ru",method="match_list"),5)
        async with self.sessions() as db:
            d2={row["method"]:row for row in await pace_diagnostics(db,"ru")}
        self.assertEqual(d2[method]["spacing_seconds"],10)
        self.assertEqual(d2[method]["clean_successes"],0)
        self.assertEqual(d2[method]["http_429"],1)
        self.assertEqual(d2[method]["last_limit_type"],"unknown")
        self.assertEqual(d2[method]["retry_after"],6)
        self.assertLess(d2[method]["last_pressure_seconds_ago"],5)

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
        with patch.dict(os.environ,{"GAME_PROVIDER":"demo"}):
            r=await ca.post("/api/v1/tournaments",json={"name":"Учебный кубок","platform":"ru","capacity":4,"best_of":1,"starts_at":self.future})
        self.assertEqual(r.status_code,201,r.text);t=r.json();path=f"/api/v1/tournaments/{t['id']}"
        for cl,team in zip((ca,cb,cc,cd),teams):
            r=await cl.post(path+"/entries",json={"team_id":team["id"]})
            self.assertEqual(r.status_code,201,r.text)
            r=await ca.post(path+f"/entries/{team['id']}/decision",json={"approve":True})
            self.assertEqual(r.status_code,200,r.text)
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

    async def test_tournament_admission_and_roster_rules(self):
        ca,ua=await self.client("OrgOne");cb,ub=await self.client("CapTwo")
        a,b=await self.team(ca,"Admission one"),await self.team(cb,"Admission two")
        body={"name":"Admission Cup","platform":"ru","capacity":2,"best_of":1,"starts_at":self.future}
        with patch.dict(os.environ,{"GAME_PROVIDER":"riot"}):
            r=await ca.post("/api/v1/tournaments",json=body);self.assertEqual(r.status_code,422)
            r=await ca.post("/api/v1/tournaments",json={**body,"capacity":4});self.assertEqual(r.status_code,201)
            path=f"/api/v1/tournaments/{r.json()['id']}"
            self.assertEqual((await ca.post(path+"/entries",json={"team_id":a["id"]})).status_code,409)
        with patch.dict(os.environ,{"GAME_PROVIDER":"demo"}):
            r=await ca.post("/api/v1/tournaments",json={**body,"name":"Учебный допуск"});self.assertEqual(r.status_code,201)
        path=f"/api/v1/tournaments/{r.json()['id']}"
        r=await ca.post(path+"/entries",json={"team_id":a["id"]});self.assertEqual(r.status_code,201)
        self.assertEqual(r.json()["entries"][0]["status"],"pending")
        self.assertEqual((await cb.post(path+f"/entries/{a['id']}/decision",json={"approve":True})).status_code,403)
        self.assertEqual((await ca.post(path+"/start")).status_code,409)
        r=await ca.post(path+f"/entries/{a['id']}/decision",json={"approve":True})
        self.assertEqual(r.json()["admitted_count"],1)
        r=await cb.post(path+"/entries",json={"team_id":b["id"]});self.assertEqual(r.status_code,201)
        r=await ca.post(path+f"/entries/{b['id']}/decision",json={"approve":False,"note":"Демо отказ"})
        self.assertEqual(r.json()["admitted_count"],1)
        r=await cb.post(path+"/entries",json={"team_id":b["id"]});self.assertEqual(r.status_code,201)
        r=await ca.post(path+f"/entries/{b['id']}/decision",json={"approve":True})
        self.assertEqual(r.json()["admitted_count"],2)
        r=await cb.post(path+f"/entries/{b['id']}/withdraw");self.assertEqual(r.json()["admitted_count"],1)
        r=await cb.post(path+"/entries",json={"team_id":b["id"]});self.assertEqual(r.status_code,201)
        r=await ca.post(path+f"/entries/{b['id']}/decision",json={"approve":True})
        self.assertEqual((await ca.post(path+"/start")).status_code,200)

    @unittest.skipUnless(os.getenv("SCRIMOPS_TEST_POSTGRES_URL"),"PostgreSQL concurrency test")
    async def test_concurrent_booking_accepts_only_one_overlap(self):
        ca,_=await self.client("ParallelA");cb,_=await self.client("ParallelB");cc,_=await self.client("ParallelC")
        a,b,c=await self.team(ca,"Concurrent One"),await self.team(cb,"Concurrent Two"),await self.team(cc,"Concurrent Three")
        body={"team_id":a["id"],"starts_at":self.future,"duration_minutes":90,"best_of":3}
        first=(await ca.post("/api/v1/scrims",json={**body,"opponent_id":b["id"]})).json()
        second=(await ca.post("/api/v1/scrims",json={**body,"opponent_id":c["id"]})).json()
        res=await asyncio.gather(
            cb.post(f"/api/v1/scrims/{first['id']}/reply",json={"team_id":b["id"],"expected_version":1,"action":"accept"}),
            cc.post(f"/api/v1/scrims/{second['id']}/reply",json={"team_id":c["id"],"expected_version":1,"action":"accept"}))
        self.assertEqual(sorted(r.status_code for r in res),[200,409],[r.text for r in res])
        self.assertEqual(sum(s["status"]=="confirmed" for s in (await ca.get("/api/v1/scrims")).json()),1)

    @unittest.skipUnless(os.getenv("SCRIMOPS_TEST_POSTGRES_URL"),"PostgreSQL concurrency test")
    async def test_concurrent_invitation_acceptance_has_one_winner(self):
        ca,_=await self.client("InviteCaptain");cb,ub=await self.client("InviteOne");cc,uc=await self.client("InviteTwo")
        a=await self.team(ca,"Concurrent Invite")
        path=f"/api/v1/teams/{a['id']}/invitations"
        first=(await ca.post(path,json={"user_id":ub["id"],"position":"MIDDLE"})).json()
        second=(await ca.post(path,json={"user_id":uc["id"],"position":"MIDDLE"})).json()
        res=await asyncio.gather(cb.post(f"/api/v1/invitations/{first['id']}/answer",json={"accept":True}),
                                 cc.post(f"/api/v1/invitations/{second['id']}/answer",json={"accept":True}))
        self.assertEqual(sorted(r.status_code for r in res),[200,409],[r.text for r in res])
        self.assertEqual(len((await ca.get(f"/api/v1/teams/{a['id']}")).json()["roster"]),2)

    async def test_tournament_reports_dispute_and_manual_resolution(self):
        ca,_=await self.client("CupCapA");cb,_=await self.client("CupCapB");cc,_=await self.client("CupViewer")
        a,b=await self.team(ca,"Cup two A"),await self.team(cb,"Cup two B")
        with patch.dict(os.environ,{"GAME_PROVIDER":"demo"}):
            r=await ca.post("/api/v1/tournaments",json={"name":"Cup reports","platform":"ru","capacity":2,"best_of":3,"starts_at":self.future})
        path=f"/api/v1/tournaments/{r.json()['id']}"
        for cl,team in ((ca,a),(cb,b)):
            await cl.post(path+"/entries",json={"team_id":team["id"]})
            await ca.post(path+f"/entries/{team['id']}/decision",json={"approve":True})
        r=await ca.post(path+"/start")
        m=r.json()["matches"][0]
        endpoint=path+f"/matches/{m['id']}"
        self.assertEqual((await cc.get(endpoint+"/reports")).status_code,403)
        r=await ca.post(endpoint+"/reports",json={"team_id":a["id"],"wins_for":2,"wins_against":1,"note":"A note"})
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()["matches"][0]["report_state"],"reported")
        r=await cb.post(endpoint+"/reports",json={"team_id":b["id"],"wins_for":2,"wins_against":1,"note":"B note"})
        self.assertEqual(r.status_code,200,r.text);m=r.json()["matches"][0]
        self.assertEqual(m["report_state"],"disputed");self.assertIsNone(m["winner_id"])
        reports=(await ca.get(endpoint+"/reports")).json()["reports"]
        self.assertEqual(len(reports),2)
        self.assertEqual((await cc.get(endpoint+"/materials")).status_code,403)
        self.assertEqual((await cc.post(endpoint+"/materials",json={"note":"Unauthorised","team_id":a['id']})).status_code,403)
        self.assertEqual((await cb.post(endpoint+"/materials",json={"note":"Bad url","team_id":b['id'],"url":"javascript:alert(1)"})).status_code,422)
        self.assertEqual((await cb.post(endpoint+"/materials",json={"note":"Wrong captain","team_id":a['id']})).status_code,403)
        req=await ca.post(endpoint+"/materials",json={"note":"Дополнительные материалы"});self.assertEqual(req.status_code,201,req.text)
        ev=await cb.post(endpoint+"/materials",json={"note":"Учебный протокол","team_id":b['id'],"url":"https://example.test/match"});self.assertEqual(ev.status_code,201,ev.text)
        self.assertEqual({x['kind'] for x in (await ca.get(endpoint+"/materials")).json()['materials']},{'request','evidence'})
        self.assertNotIn('Учебный протокол',(await cc.get(path)).text)
        self.assertEqual((await cb.post(endpoint+"/score",json={"score_a":2,"score_b":1})).status_code,403)
        self.assertEqual((await ca.post(endpoint+"/score",json={"score_a":2,"score_b":1})).status_code,409)
        r=await ca.post(endpoint+"/score",json={"score_a":2,"score_b":1,"reason":"Ручная учебная сверка"})
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()["status"],"completed")
        self.assertEqual(r.json()["matches"][0]["report_state"],"completed")
        archive=(await cb.get(endpoint+"/materials")).json();self.assertTrue(archive['closed']);self.assertEqual(len(archive['materials']),2)
        self.assertEqual((await cb.post(endpoint+"/materials",json={"note":"Late edit","team_id":b['id']})).status_code,409)

    async def test_saved_game_reference_is_not_account_verification(self):
        a,_=await self.client("LinkOne");b,_=await self.client("LinkTwo")
        body={"game_name":"Raven","tag_line":"RU1","platform":"ru","lookup":True}
        with patch.dict(os.environ,{"GAME_PROVIDER":"demo","RIOT_API_KEY":""}):
            r=await a.post("/api/v1/game-accounts",json=body);self.assertEqual(r.status_code,201,r.text)
            link=r.json()
            self.assertFalse(link["verified"]);self.assertEqual(link["source"],"demo")
            r=await a.post("/api/v1/game-accounts",json={**body,"game_name":"raven"})
            self.assertEqual(r.json()["id"],link["id"])
            self.assertEqual((await a.post("/api/v1/game-accounts",json={**body,"game_name":"Unknown"})).status_code,404)
        self.assertEqual((await b.get("/api/v1/game-accounts/me")).json(),[])
        self.assertEqual((await b.delete("/api/v1/game-accounts/"+link["id"])).status_code,404)
        with patch.dict(os.environ,{"GAME_PROVIDER":"riot","RIOT_API_KEY":""}):
            r=await b.post("/api/v1/game-accounts",json={**body,"lookup":False})
            self.assertEqual(r.status_code,201,r.text);self.assertFalse(r.json()["verified"]);self.assertEqual(r.json()["source"],"manual")

    async def test_delegated_roles_and_team_training_permissions(self):
        cap,cu=await self.client("TeamBoss");manager,mu=await self.client("ManagerA")
        coach,hu=await self.client("CoachA");outsider,ou=await self.client("OtherA")
        competitor,eu=await self.client("EnemyA")
        t=await self.team(cap,"Training team");opp=await self.team(competitor,"Competitor")
        root=f"/api/v1/teams/{t['id']}"
        for client,owner,position,role in ((manager,mu,"MIDDLE","manager"),(coach,hu,"UTILITY","coach")):
            r=await cap.post(root+"/invitations",json={"user_id":owner["id"],"position":position})
            self.assertEqual(r.status_code,201,r.text)
            await client.post("/api/v1/invitations/"+r.json()["id"]+"/answer",json={"accept":True})
            r=await cap.patch(root+f"/members/{owner['id']}/role",json={"role":role});self.assertEqual(r.status_code,200,r.text)
        self.assertEqual((await manager.patch(root+f"/members/{hu['id']}/role",json={"role":"manager"})).status_code,403)
        self.assertEqual((await coach.post(root+"/invitations",json={"user_id":ou["id"],"position":"BOTTOM"})).status_code,403)
        self.assertEqual((await manager.post(root+"/invitations",json={"user_id":ou["id"],"position":"BOTTOM"})).status_code,201)
        # Scheduling is delegated, score authorization is not.
        r=await manager.post("/api/v1/scrims",json={"team_id":t["id"],"opponent_id":opp["id"],"starts_at":self.future,"duration_minutes":90,"best_of":3})
        self.assertEqual(r.status_code,201,r.text);scrim=r.json()
        path=f"/api/v1/scrims/{scrim['id']}"
        r=await competitor.post(path+"/reply",json={"team_id":opp["id"],"expected_version":1,"action":"accept"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual((await manager.post(path+"/reports",json={"team_id":t["id"],"expected_version":2,"wins_for":2,"wins_against":1})).status_code,403)
        # Coach creates a task, a chosen member can complete it, others cannot.
        path=root+"/training"
        self.assertEqual((await outsider.get(path)).status_code,404)
        self.assertEqual((await manager.post(path,json={"title":"Нельзя назначать"})).status_code,403)
        r=await coach.post(path,json={"title":"Проверить фарм","assignee_id":mu["id"],"note":"После 15 минуты"})
        self.assertEqual(r.status_code,201,r.text);task=r.json()["id"]
        self.assertEqual(len((await manager.get(path)).json()),1)
        self.assertEqual((await outsider.patch(path+"/"+task,json={"completed":True})).status_code,404)
        self.assertEqual((await manager.patch(path+"/"+task,json={"completed":True})).json()["completed"],True)
        self.assertEqual((await manager.delete(path+"/"+task)).status_code,403)
        self.assertEqual((await coach.delete(path+"/"+task)).status_code,200)
        # Revoke role and immediately disable further delegated actions.
        await cap.patch(root+f"/members/{mu['id']}/role",json={"role":"member"})
        self.assertEqual((await manager.post(root+"/invitations",json={"user_id":ou["id"],"position":"JUNGLE"})).status_code,403)

    async def test_notification_preferences_and_private_support_queue(self):
        a,ua=await self.client("PrefsA");b,ub=await self.client("PrefsB");operator,uo=await self.client("SupportOperator")
        prefs='/api/v1/settings/notifications'
        self.assertTrue((await a.get(prefs)).json()['team'])
        r=await b.put(prefs,json={'team':False,'scrim':True,'tournament':True,'training':True});self.assertEqual(r.status_code,200);self.assertFalse(r.json()['team'])
        team=await self.team(a,"Preferences test")
        self.assertEqual((await a.post('/api/v1/teams/'+team['id']+'/invitations',json={'user_id':ub['id'],'position':'MIDDLE'})).status_code,201)
        self.assertEqual((await b.get('/api/v1/notifications/unread-count')).json()['count'],0)
        self.assertEqual(len((await b.get('/api/v1/invitations')).json()),1)
        await b.put(prefs,json={'team':True,'scrim':True,'tournament':True,'training':True})
        await a.post('/api/v1/teams/'+team['id']+'/invitations',json={'user_id':ub['id'],'position':'JUNGLE'})
        self.assertEqual((await b.get('/api/v1/notifications/unread-count')).json()['count'],1)
        ticket=await b.post('/api/v1/support/tickets',json={'category':'bug','subject':'Test issue','body':'The synthetic issue report'})
        self.assertEqual(ticket.status_code,201,ticket.text);id=ticket.json()['id']
        self.assertEqual((await a.get('/api/v1/support/tickets')).json(),[])
        self.assertEqual((await a.get('/api/v1/admin/support')).status_code,403)
        self.assertEqual((await a.post('/api/v1/admin/support/'+id+'/resolve',json={'response':'Done'})).status_code,403)
        async with self.sessions.begin() as db:
            op=await db.get(User,uo['id']);op.is_admin=True
        self.assertEqual(len((await operator.get('/api/v1/admin/support')).json()),1)
        self.assertEqual((await operator.post('/api/v1/admin/support/'+id+'/resolve',json={'response':'Resolved internally'})).status_code,200)
        self.assertEqual((await b.get('/api/v1/support/tickets')).json()[0]['response'],'Resolved internally')
        self.assertEqual((await b.get('/api/v1/notifications/unread-count')).json()['count'],2)

    async def test_manual_dispute_materials_and_archive(self):
        a,ua=await self.client("EvidenceA");b,ub=await self.client("EvidenceB");operator,uo=await self.client("EvidenceAdmin");other,ux=await self.client("EvidenceOther")
        ta=await self.team(a,"Evidence A");tb=await self.team(b,"Evidence B")
        async with self.sessions.begin() as db:
            op=await db.get(User,uo['id']);op.is_admin=True
        r=await a.post('/api/v1/scrims',json={'team_id':ta['id'],'opponent_id':tb['id'],'starts_at':self.future,'duration_minutes':60,'best_of':3});self.assertEqual(r.status_code,201,r.text)
        id=r.json()['id'];path='/api/v1/scrims/'+id
        s=(await b.post(path+'/reply',json={'team_id':tb['id'],'expected_version':1,'action':'accept'})).json()
        self.assertEqual((await a.post(path+'/dispute/open',json={'team_id':ta['id'],'expected_version':s['version'],'note':'manual dispute'})).status_code,409)
        with patch('app.platform.scrims.now',return_value=s['starts_at']+s['duration_minutes']*60+1):
            c=await a.post(path+'/dispute/open',json={'team_id':ta['id'],'expected_version':s['version'],'note':'Протокол встречи','url':'https://example.test/protocol'})
        self.assertEqual(c.status_code,200,c.text);self.assertEqual(c.json()['status'],'disputed');self.assertEqual(len(c.json()['messages']),1)
        self.assertEqual((await other.get(path+'/dispute')).status_code,403)
        self.assertEqual((await b.post(path+'/dispute/messages',json={'team_id':tb['id'],'note':'Проверка','url':'javascript:alert(1)'})).status_code,422)
        self.assertEqual((await b.post(path+'/dispute/messages',json={'team_id':tb['id'],'note':'Ответ капитана'})).status_code,201)
        self.assertEqual((await operator.post(path+'/dispute/messages',json={'note':'Запросить протокол'})).status_code,201)
        self.assertEqual(len((await a.get(path+'/dispute')).json()['messages']),3)
        resolution=await operator.post('/api/v1/admin/disputes/'+id+'/resolve',json={'score_a':2,'score_b':1,'reason':'Проверены материалы обеих сторон'})
        self.assertEqual(resolution.status_code,200,resolution.text)
        archived=(await operator.get('/api/v1/admin/disputes?closed=true')).json();self.assertIn(id,[x['id'] for x in archived]);c=(await b.get(path+'/dispute')).json();self.assertEqual(c['status'],'resolved');self.assertEqual(len(c['messages']),3)
        self.assertEqual((await b.post(path+'/dispute/messages',json={'team_id':tb['id'],'note':'поздно'})).status_code,409)

    async def test_personal_challenge_and_friendly_duel_unverified_private(self):
        a,ua=await self.client("ChallengeA");b,ub=await self.client("ChallengeB");c,uc=await self.client("ChallengeOther")
        with patch.dict(os.environ,{'GAME_PROVIDER':'demo'}):
            la=(await a.post('/api/v1/game-accounts',json={'game_name':'Raven','tag_line':'RU1','platform':'ru','lookup':True})).json()
            lb=(await b.post('/api/v1/game-accounts',json={'game_name':'Atlas','tag_line':'NH1','platform':'ru','lookup':True})).json()
            base='/api/v1/challenges'
            self.assertEqual((await b.post(base,json={'link_id':la['id'],'template_id':'farm','duration_days':3})).status_code,404)
            r=await a.post(base,json={'link_id':la['id'],'template_id':'farm','duration_days':3});self.assertEqual(r.status_code,201,r.text);challenge=r.json();self.assertFalse(challenge['profile']['verified'])
            self.assertEqual((await b.get(base)).json(),[]);self.assertEqual((await b.post(base+'/'+challenge['id']+'/check')).status_code,404)
            checked=(await a.post(base+'/'+challenge['id']+'/check')).json();self.assertEqual(checked['status'],'completed');self.assertTrue(checked['demo']);self.assertGreaterEqual(checked['best_value'],180)
            r=await a.post(base+'/duels/create',json={'link_id':la['id'],'template_id':'farm','duration_days':3,'opponent_handle':'ChallengeB'});self.assertEqual(r.status_code,201,r.text);d=r.json();path=base+'/duels/'+d['id'];self.assertEqual(d['status'],'pending')
            self.assertEqual((await c.get(base+'/duels/list')).json(),[]);self.assertEqual((await c.post(path+'/check')).status_code,404)
            self.assertEqual((await a.post(path+'/answer',json={'accept':True,'link_id':la['id']})).status_code,403)
            self.assertEqual((await b.post(path+'/answer',json={'accept':True,'link_id':lb['id']})).json()['status'],'active')
            result=(await b.post(path+'/check')).json();self.assertEqual(result['status'],'draw');self.assertEqual(result['a_best'],result['b_best']);self.assertTrue(result['demo'])
            self.assertFalse(result['profile_b']['verified'])
        from app.platform.challenges import best
        self.assertIsNone(best([{'id':'too-old','started_at':1000,'queue_id':420,'duration_seconds':1800,'cs':500}],'cs',2000,3000))

    async def test_tournament_sixteen_team_bracket(self):
        from app.platform.models import Tournament,Team,Entry
        a,ua=await self.client("CupSixteen")
        with patch.dict(os.environ,{'GAME_PROVIDER':'demo'}):
            r=await a.post('/api/v1/tournaments',json={'name':'Cup16','platform':'ru','capacity':16,'best_of':1,'starts_at':self.future})
        self.assertEqual(r.status_code,201,r.text);tid=r.json()['id']
        async with self.sessions.begin() as db:
            for i in range(16):
                user=User(email=f'fake16-{i}@example.test',handle=f'fake16-{i}',display_name=f'Fake16-{i}',password_hash='synthetic-not-used');db.add(user);await db.flush()
                t=Team(name=f'Fake team {i}',slug=f'fake-team-{i}',platform='ru',captain_id=user.id);db.add(t);await db.flush();db.add(Membership(team_id=t.id,user_id=user.id,position='TOP',role='captain'));db.add(Entry(tournament_id=tid,team_id=t.id,status='admitted'))
        r=await a.post('/api/v1/tournaments/'+tid+'/start');self.assertEqual(r.status_code,200,r.text);matches=r.json()['matches'];self.assertEqual(len(matches),15);self.assertEqual(sum(m['round']==1 for m in matches),8);self.assertTrue(all(m['team_a'] and m['team_b'] for m in matches if m['round']==1))

    async def test_tournament_draft_regulation_seed_and_round_schedule(self):
        a,ua=await self.client("DraftOrganizer");b,ub=await self.client("DraftCaptain")
        ta=await self.team(a,"Draft Team A");tb=await self.team(b,"Draft Team B")
        body={'name':'Draft Cup','platform':'ru','capacity':2,'best_of':3,'starts_at':self.future,'publish':False,'rules':'Учебные правила'}
        with patch.dict(os.environ,{'GAME_PROVIDER':'demo'}):
            result=await a.post('/api/v1/tournaments',json=body)
        self.assertEqual(result.status_code,201,result.text);t=result.json();self.assertEqual(t['status'],'draft');base='/api/v1/tournaments/'+t['id']
        self.assertEqual((await b.get(base)).status_code,404)
        self.assertNotIn(t['id'],[x['id'] for x in (await b.get('/api/v1/tournaments')).json()])
        self.assertIn(t['id'],[x['id'] for x in (await a.get('/api/v1/tournaments/mine')).json()])
        self.assertEqual((await b.post(base+'/publish')).status_code,403)
        self.assertEqual((await a.patch(base+'/draft',json={**body,'rules':'Уточнённые правила'})).json()['rules'],'Уточнённые правила')
        self.assertEqual((await a.post(base+'/publish')).json()['status'],'registration')
        self.assertEqual((await a.post(base+'/entries',json={'team_id':ta['id']})).status_code,201)
        self.assertEqual((await a.patch(base+'/registration',json={'closed':True})).json()['status'],'closed')
        self.assertEqual((await b.post(base+'/entries',json={'team_id':tb['id']})).status_code,409)
        self.assertEqual((await a.post(base+'/entries/'+ta['id']+'/decision',json={'approve':True})).status_code,200)
        self.assertEqual((await a.patch(base+'/registration',json={'closed':False})).status_code,200)
        self.assertEqual((await b.post(base+'/entries',json={'team_id':tb['id']})).status_code,201)
        self.assertEqual((await a.post(base+'/entries/'+tb['id']+'/decision',json={'approve':False})).status_code,422)
        self.assertEqual((await a.post(base+'/entries/'+tb['id']+'/decision',json={'approve':True})).status_code,200)
        review=await b.get(base+'/entries/'+tb['id']+'/review');self.assertEqual(review.json()['status'],'admitted')
        self.assertEqual((await b.get(base+'/entries/'+ta['id']+'/review')).status_code,403)
        self.assertEqual((await b.post(base+'/entries/'+tb['id']+'/refresh-roster')).status_code,200)
        self.assertEqual((await a.post(base+'/seed',json={'team_ids':[ta['id'],ta['id']]})).status_code,422)
        order=[tb['id'],ta['id']];self.assertEqual((await a.post(base+'/seed',json={'team_ids':order})).json()['seed_order'],order)
        started=(await a.post(base+'/start')).json();m=started['matches'][0];self.assertEqual(m['team_a']['id'],tb['id'])
        stamp=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()
        self.assertEqual((await b.patch(base+'/rounds/1/schedule',json={'starts_at':stamp})).status_code,403)
        r=await a.patch(base+'/rounds/1/schedule',json={'starts_at':stamp});self.assertEqual(r.status_code,200,r.text);self.assertIsNotNone(r.json()['matches'][0]['scheduled_at'])
        self.assertEqual((await b.post(base+'/entries/'+tb['id']+'/refresh-roster')).status_code,409)

    async def test_neutral_practice_queue_pair_ready_and_cancel(self):
        a,ua=await self.client("QueueA");b,ub=await self.client("QueueB");c,uc=await self.client("QueueC")
        ta=await self.team(a,"Queue A");tb=await self.team(b,"Queue B");tc=await self.team(c,"Queue C")
        pa='/api/v1/practice-queue/'+ta['id'];pb='/api/v1/practice-queue/'+tb['id'];pc='/api/v1/practice-queue/'+tc['id']
        join={'starts_at':self.future,'duration_minutes':90,'best_of':3}
        with patch.dict(os.environ,{'GAME_PROVIDER':'riot'}):
            self.assertEqual((await a.post(pa+'/join',json=join)).status_code,409)
        with patch.dict(os.environ,{'GAME_PROVIDER':'demo'}):
            if self.admin:responses=await asyncio.gather(a.post(pa+'/join',json=join),b.post(pb+'/join',json=join))
            else:responses=[await a.post(pa+'/join',json=join),await b.post(pb+'/join',json=join)]
            self.assertEqual([r.status_code for r in responses],[200,200],[r.text for r in responses])
            qa=(await a.get(pa)).json();qb=(await b.get(pb)).json();self.assertEqual(qa['status'],'found');self.assertEqual(qb['status'],'found');self.assertEqual(qa['pair_id'],qb['pair_id'])
            self.assertEqual((await c.get(pa)).status_code,404)
            self.assertEqual((await c.post(pa+'/ready',json={'pair_id':qa['pair_id']})).status_code,403)
            first=(await a.post(pa+'/ready',json={'pair_id':qa['pair_id']})).json();self.assertTrue(first['ready']);self.assertEqual(first['status'],'found');self.assertIsNone(first['scrim_id'])
            second=(await b.post(pb+'/ready',json={'pair_id':qb['pair_id']})).json();self.assertEqual(second['status'],'confirmed');self.assertIsNotNone(second['scrim_id'])
            self.assertEqual((await a.get(pa)).json()['scrim_id'],second['scrim_id'])
            self.assertEqual((await a.get('/api/v1/scrims')).json()[0]['status'],'confirmed')
            later={'starts_at':(datetime.now(timezone.utc)+timedelta(days=2)).isoformat(),'duration_minutes':90,'best_of':3}
            await a.post(pa+'/join',json=later);await b.post(pb+'/join',json=later)
            now_b=(await b.get(pb)).json();self.assertEqual(now_b['status'],'found')
            self.assertEqual((await b.post(pb+'/cancel',json={'run_id':now_b['run_id']})).json()['status'],'cancelled')
            self.assertEqual((await a.get(pa)).json()['status'],'searching')
            self.assertEqual((await b.post(pb+'/ready',json={'pair_id':qb['pair_id']})).status_code,409)
            now_a=(await a.get(pa)).json()
            with patch('app.platform.practice_queue.now',return_value=now_a['expires_at']+1):
                self.assertEqual((await a.get(pa)).json()['status'],'expired')

    async def test_coach_reports_and_notes_privacy(self):
        a,ua=await self.client("CoachCaptain")
        b,ub=await self.client("CoachPlayer")
        c,uc=await self.client("CoachOther")
        d,ud=await self.client("CoachStranger")
        team=await self.team(a,"Coach Team")
        for client,uid,pos in [(b,ub['id'],'MIDDLE'),(c,uc['id'],'JUNGLE')]:
            invite=(await a.post('/api/v1/teams/'+team['id']+'/invitations',json={'user_id':uid,'position':pos})).json()
            self.assertEqual((await client.post('/api/v1/invitations/'+invite['id']+'/answer',json={'accept':True})).status_code,200)
        base='/api/v1/teams/'+team['id']+'/training'
        task=(await a.post(base,json={'title':'Practice','note':'Goal','assignee_id':ub['id']})).json()
        path=base+'/'+task['id']
        self.assertEqual((await c.post(path+'/reports',json={'note':'not assigned'})).status_code,403)
        self.assertEqual((await b.post(path+'/reports',json={'note':'completed practice'})).status_code,200)
        self.assertEqual((await c.get(path+'/reports')).json(),[])
        self.assertEqual((await a.get(path+'/reports')).json()[0]['note'],'completed practice')
        self.assertEqual((await d.get(path+'/reports')).status_code,404)
        self.assertEqual((await b.patch(path+'/details',json={'title':'Rename','assignee_id':ub['id']})).status_code,403)
        self.assertEqual((await a.patch(path+'/details',json={'title':'Rename','assignee_id':ub['id']})).status_code,200)
        note=(await a.post(base+'/notes',json={'title':'Private instruction','note':'For staff','visible_to_team':False})).json()
        self.assertEqual((await b.get(base+'/notes')).json(),[])
        self.assertEqual((await d.get(base+'/notes')).status_code,404)
        self.assertEqual((await b.patch(base+'/notes/'+note['id'],json={'title':'Edited','note':'x','visible_to_team':True})).status_code,403)
        self.assertEqual((await a.patch(base+'/notes/'+note['id'],json={'title':'Shared instruction','note':'For team','visible_to_team':True})).status_code,200)
        self.assertEqual((await b.get(base+'/notes')).json()[0]['title'],'Shared instruction')
        self.assertEqual((await a.delete(path)).status_code,200)
        self.assertEqual((await a.get(path+'/reports')).status_code,404)

    async def test_notification_filters_count_and_mark_all_private(self):
        a,ua=await self.client("NoticeCaptain")
        b,ub=await self.client("NoticePlayer")
        team=await self.team(a,"Notice Team")
        await a.post('/api/v1/teams/'+team['id']+'/invitations',json={'user_id':ub['id'],'position':'MIDDLE'})
        self.assertEqual((await b.get('/api/v1/notifications/unread-count')).json()['count'],1)
        n=(await b.get('/api/v1/notifications?read=false&category=team')).json()
        self.assertEqual(len(n),1);self.assertEqual(n[0]['category'],'team')
        self.assertEqual((await b.get('/api/v1/notifications?category=scrim')).json(),[])
        self.assertEqual((await a.post('/api/v1/notifications/'+n[0]['id']+'/read')).status_code,404)
        self.assertEqual((await b.post('/api/v1/notifications/read-all')).json()['changed'],1)
        self.assertEqual((await b.get('/api/v1/notifications/unread-count')).json()['count'],0)
        self.assertEqual(len((await b.get('/api/v1/notifications?read=true')).json()),1)
        self.assertEqual((await b.get('/api/v1/notifications?read=false')).json(),[])
        await b.post('/api/v1/teams/'+team['id']+'/applications',json={'position':'JUNGLE','note':'hi'})
        self.assertEqual((await a.get('/api/v1/notifications/unread-count')).json()['count'],1)
        self.assertEqual((await b.post('/api/v1/notifications/read-all')).json()['changed'],0)
        self.assertEqual((await a.get('/api/v1/notifications/unread-count')).json()['count'],1)

    async def test_scrim_availability_slot_single_offer_and_permissions(self):
        a,ua=await self.client("SlotOwner")
        b,ub=await self.client("SlotGuest")
        c,uc=await self.client("SlotOther")
        ta=await self.team(a,"Slot Owner");tb=await self.team(b,"Slot Guest");tc=await self.team(c,"Slot Other")
        body={"team_id":ta['id'],"starts_at":self.future,"duration_minutes":90,"best_of":3}
        p=await a.post('/api/v1/scrims/slots',json=body);self.assertEqual(p.status_code,201,p.text);slot=p.json()
        self.assertEqual((await b.post('/api/v1/scrims/slots',json=body)).status_code,403)
        self.assertEqual((await a.post('/api/v1/scrims/slots',json=body)).status_code,409)
        public=await b.get('/api/v1/scrims/slots',params={'platform':'ru','best_of':3});self.assertEqual(public.status_code,200,public.text);self.assertEqual([x['id'] for x in public.json()],[slot['id']])
        self.assertEqual((await b.get('/api/v1/scrims/slots?mine=true')).json(),[])
        path='/api/v1/scrims/slots/'+slot['id']
        self.assertEqual((await b.post(path+'/withdraw')).status_code,403)
        self.assertEqual((await a.post(path+'/offer',json={'team_id':ta['id']})).status_code,403)
        if self.admin:
            offers=await asyncio.gather(b.post(path+'/offer',json={'team_id':tb['id']}),c.post(path+'/offer',json={'team_id':tc['id']}))
        else:offers=[await b.post(path+'/offer',json={'team_id':tb['id']}),await c.post(path+'/offer',json={'team_id':tc['id']})]
        self.assertEqual(sorted(r.status_code for r in offers),[201,409]);scrim=next(r.json() for r in offers if r.status_code==201)
        self.assertEqual((await b.get('/api/v1/scrims/slots')).json(),[])
        own=(await a.get('/api/v1/scrims/slots?mine=true')).json();self.assertEqual(own[0]['status'],'consumed');self.assertEqual(own[0]['scrim_id'],scrim['id'])
        accept=await a.post('/api/v1/scrims/'+scrim['id']+'/reply',json={'team_id':ta['id'],'expected_version':1,'action':'accept'});self.assertEqual(accept.status_code,200,accept.text)
        later=(datetime.now(timezone.utc)+timedelta(days=3)).isoformat()
        second=await a.post('/api/v1/scrims/slots',json={**body,'starts_at':later});self.assertEqual(second.status_code,201,second.text)
        path2='/api/v1/scrims/slots/'+second.json()['id'];self.assertEqual((await a.post(path2+'/withdraw')).json()['status'],'withdrawn')
        self.assertEqual((await b.post(path2+'/offer',json={'team_id':tb['id']})).status_code,409)
        later2=(datetime.now(timezone.utc)+timedelta(days=5)).isoformat()
        slot3=(await a.post('/api/v1/scrims/slots',json={**body,'starts_at':later2})).json()
        s3=(await b.post('/api/v1/scrims',json={'team_id':tb['id'],'opponent_id':ta['id'],'starts_at':later2,'duration_minutes':90,'best_of':3})).json()
        self.assertEqual((await a.post('/api/v1/scrims/'+s3['id']+'/reply',json={'team_id':ta['id'],'expected_version':1,'action':'accept'})).status_code,200)
        public=(await c.get('/api/v1/scrims/slots')).json();self.assertNotIn(slot3['id'],[x['id'] for x in public])
        own=(await a.get('/api/v1/scrims/slots?mine=true')).json();self.assertEqual(next(x for x in own if x['id']==slot3['id'])['status'],'blocked')


    async def test_withdraw_invitation_and_application_cannot_be_accepted(self):
        a,ua=await self.client("WithdrawCaptain")
        b,ub=await self.client("WithdrawPlayer")
        other,uo=await self.client("WithdrawOther")
        team=await self.team(a,"Withdraw Team")
        inv=(await a.post('/api/v1/teams/'+team['id']+'/invitations',json={'user_id':ub['id'],'position':'MIDDLE'})).json()
        path='/api/v1/invitations/'+inv['id']+'/withdraw'
        self.assertEqual((await b.post(path)).status_code,403)
        self.assertEqual((await a.post(path)).json()['status'],'withdrawn')
        self.assertEqual((await a.post(path)).json()['status'],'withdrawn')
        self.assertEqual((await b.post('/api/v1/invitations/'+inv['id']+'/answer',json={'accept':True})).status_code,409)
        res=await b.post('/api/v1/teams/'+team['id']+'/applications',json={'position':'MIDDLE','note':'hi'})
        self.assertEqual(res.status_code,201,res.text)
        item=res.json();path='/api/v1/applications/'+item['id']+'/withdraw'
        self.assertEqual((await other.post(path)).status_code,404)
        self.assertEqual((await a.post(path)).status_code,404)
        self.assertEqual((await b.post(path)).json()['status'],'withdrawn')
        self.assertEqual((await a.post('/api/v1/applications/'+item['id']+'/answer',json={'accept':True})).status_code,409)
        self.assertEqual((await b.get('/api/v1/applications')).json()[0]['status'],'withdrawn')
        self.assertEqual((await a.get('/api/v1/teams/'+team['id'])).json()['roster'][0]['user']['id'],ua['id'])

    async def test_catalog_filters_and_captain_recruitment_settings(self):
        a,ua=await self.client("CatalogCaptain")
        b,ub=await self.client("CatalogPlayer")
        data={"platform":"ru","position":"MIDDLE","rank":"Diamond","availability":"Evenings","riot_id":"Catalog#TEST","description":"description","published":True}
        self.assertEqual((await b.put('/api/v1/listings/me',json=data)).status_code,200)
        q=await a.get('/api/v1/listings',params={"search":"catalogplayer","rank":"diamond","availability":"evenings"})
        self.assertEqual([x['id'] for x in q.json()],[ub['id']])
        await b.put('/api/v1/listings/me',json={**data,"published":False})
        self.assertEqual((await a.get('/api/v1/listings',params={"search":"catalogplayer"})).json(),[])
        team=await self.team(a,"Catalog Hawks")
        fields={"name":"Catalog Hawks","description":"Test","rank_requirement":"Diamond","availability":"Evenings","recruiting":False}
        self.assertEqual((await b.patch('/api/v1/teams/'+team['id'],json=fields)).status_code,403)
        result=await a.patch('/api/v1/teams/'+team['id'],json=fields)
        self.assertEqual(result.status_code,200,result.text);self.assertFalse(result.json()['recruiting'])
        self.assertEqual((await b.get('/api/v1/teams',params={"recruiting":"true","search":"Catalog Hawks"})).json(),[])
        self.assertEqual((await b.post('/api/v1/teams/'+team['id']+'/applications',json={"position":"MIDDLE","note":"hi"})).status_code,409)
        self.assertEqual((await a.patch('/api/v1/teams/'+team['id'],json={**fields,"recruiting":True})).status_code,200)
        q=await b.get('/api/v1/teams',params={"recruiting":"true","position":"MIDDLE","rank":"diamond","availability":"evenings","search":"Catalog Hawks"})
        self.assertEqual([t['id'] for t in q.json()],[team['id']])
        self.assertEqual((await b.get('/api/v1/teams',params={"position":"TOP","search":"Catalog Hawks"})).json(),[])
        self.assertEqual((await b.post('/api/v1/teams/'+team['id']+'/applications',json={"position":"MIDDLE","note":"hi"})).status_code,201)

    async def test_verified_riot_erasure_removes_compressed_and_cached_records(self):
        if not self.admin:self.skipTest("PostgreSQL JSONB erasure integration")
        from app import lol
        from app.riot_erasure import erase,is_suppressed,fingerprints
        import json
        record={"id":"RU_1","queue_id":420,"participants":[{"puuid":"target","champion":"Ahri"}]}
        keep={"id":"RU_2","queue_id":420,"participants":[{"puuid":"other","champion":"Lux"}]}
        async with self.sessions.begin() as db:
            await lol.ensure_collector_tables(db)
            await lol.ensure_profile_cache(db)
            for match in (record,keep):
                payload,stats=lol.pack_collector_match(match)
                await db.execute(text("INSERT INTO collector_match_archive(platform,match_id,payload,stats) VALUES ('ru',:id,:payload,CAST(:stats AS jsonb))"),{"id":match["id"],"payload":payload,"stats":json.dumps(stats)})
            await db.execute(text("INSERT INTO collector_queue(platform,puuid) VALUES ('ru','target'),('ru','other')"))
            await db.execute(text("INSERT INTO player_profile_cache(game_name,tag_line,platform,match_count,data) VALUES ('owner','tag','ru',2,CAST(:d AS jsonb))"),{"d":json.dumps({"matches":[record,keep]})})
        subject={"puuid":"target","game_name":"Target","tag_line":"TAG"}
        check=await erase(subject,False,self.sessions)
        self.assertEqual(check["collector_match_archive"],1)
        self.assertFalse(await is_suppressed(fingerprints("target"),self.sessions))
        applied=await erase(subject,True,self.sessions)
        self.assertEqual(applied["collector_match_archive"],1)
        self.assertTrue(await is_suppressed(fingerprints("target"),self.sessions))
        async with self.sessions.begin() as db:
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_match_archive WHERE match_id='RU_2'")),1)
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_match_archive WHERE match_id='RU_1'")),0)
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM player_profile_cache")),0)
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_queue WHERE puuid='target'")),0)

    async def test_history_window_and_cap_preserve_existing_archives(self):
        if not self.admin:self.skipTest("PostgreSQL history integration")
        from app import lol
        from unittest.mock import AsyncMock
        import json
        cutoff=int(datetime.now(timezone.utc).timestamp())
        current={"id":"RU_RECENT","started_at":(cutoff-1000)*1000,"queue_id":420}
        old={"id":"RU_OLD","started_at":(cutoff-40*86400)*1000,"queue_id":420}
        async with self.sessions.begin() as db:
            await lol.ensure_history(db)
            await db.execute(text("INSERT INTO player_match_history (game_name,tag_line,platform,puuid,cutoff,next_offset,complete,matches) VALUES ('raven','ru1','ru','fake-puuid',:cutoff,199,false,CAST(:matches AS jsonb))"),{"cutoff":cutoff,"matches":json.dumps([current,old])})
        fake=AsyncMock(side_effect=[{"puuid":"fake-puuid","gameName":"Raven","tagLine":"RU1"},["RU_RECENT"],{"puuid":"fake-puuid","gameName":"Raven","tagLine":"RU1"}])
        with patch.dict(os.environ,{"GAME_PROVIDER":"riot","RIOT_API_KEY":"test-only-placeholder"}),patch.object(lol,"SessionLocal",self.sessions),patch.object(lol,"riot_get",fake):
            c=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test");self.clients.append(c)
            result=await c.post('/api/v1/lol/players/Raven/RU1/history?platform=ru')
            self.assertEqual(result.status_code,200,result.text)
            self.assertTrue(result.json()['limited']);self.assertTrue(result.json()['complete']);self.assertEqual(result.json()['matches'],[current]);self.assertEqual(result.json()['window_days'],30)
            path=fake.await_args.args[2];self.assertIn(f'startTime={cutoff-30*86400}',path);self.assertIn('count=1',path)
            await c.post('/api/v1/lol/players/Raven/RU1/history?platform=ru');self.assertEqual(fake.await_count,3)
        async with self.sessions.begin() as db:
            self.assertEqual(await db.scalar(text("SELECT jsonb_array_length(matches) FROM player_match_history")),2)

    async def test_dashboard_latest_match_is_saved_profile_only_no_riot(self):
        from app.platform import game_accounts
        from unittest.mock import AsyncMock
        a,ua=await self.client("DashDemo")
        b,ub=await self.client("DashOther")
        with patch.dict(os.environ,{"GAME_PROVIDER":"demo"}),patch.object(game_accounts,"riot_get",new_callable=AsyncMock) as live:
            self.assertIsNone((await a.get('/api/v1/game-accounts/latest-match')).json())
            r=await a.post('/api/v1/game-accounts',json={"game_name":"Raven","tag_line":"RU1","platform":"ru","lookup":True})
            self.assertEqual(r.status_code,201,r.text)
            result=(await a.get('/api/v1/game-accounts/latest-match')).json()
            self.assertEqual(result['source'],'demo');self.assertEqual(result['match']['champion'],'Ahri')
            self.assertIsNone((await b.get('/api/v1/game-accounts/latest-match')).json())
            live.assert_not_awaited()
        with patch.dict(os.environ,{"GAME_PROVIDER":"riot"}),patch.object(game_accounts,"read_cached_profile",new_callable=AsyncMock) as cache,patch.object(game_accounts,"riot_get",new_callable=AsyncMock) as live:
            cache.return_value=None
            self.assertIsNone((await a.get('/api/v1/game-accounts/latest-match')).json())
            live.assert_not_awaited();cache.assert_awaited_once()

    async def test_password_reset_hashed_one_use_and_session_revocation(self):
        from app.platform import reset_mail
        from app.platform.models import PasswordReset
        from unittest.mock import Mock
        client,user=await self.client("RecoveryDemo")
        anonymous=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test",headers=MARKER)
        self.clients.append(anonymous)
        cfg=reset_mail.MailConfig("smtp.example.test",587,"","","no-reply@example.test","https://example.test",False)
        deliver=Mock()
        with patch.object(reset_mail,"config",return_value=None):
            self.assertEqual((await anonymous.post('/api/v1/auth/reset/request',json={'email':'nobody@example.test'})).status_code,503)
        with patch.object(reset_mail,"config",return_value=cfg),patch.object(reset_mail,"send_reset",deliver):
            one=await anonymous.post('/api/v1/auth/reset/request',json={'email':'RecoveryDemo@example.test'})
            unknown=await anonymous.post('/api/v1/auth/reset/request',json={'email':'unknown@example.test'})
            self.assertEqual(one.status_code,200);self.assertEqual(one.json(),unknown.json())
            self.assertEqual(deliver.call_count,1)
            token=deliver.call_args.args[2]
            self.assertNotIn(token,one.text)
            async with self.sessions.begin() as db:
                stored=await db.get(PasswordReset,user['id']);self.assertEqual(stored.token_hash,auth._hash_token(token));self.assertNotEqual(stored.token_hash,token)
            body={'token':token,'new_password':'new-test-password-123'}
            if self.admin:
                outcomes=await asyncio.gather(*[anonymous.post('/api/v1/auth/reset/confirm',json=body) for _ in range(2)])
                self.assertEqual(sorted(r.status_code for r in outcomes),[200,400])
            else:
                self.assertEqual((await anonymous.post('/api/v1/auth/reset/confirm',json=body)).status_code,200)
                self.assertEqual((await anonymous.post('/api/v1/auth/reset/confirm',json=body)).status_code,400)
            self.assertEqual((await client.get('/api/v1/auth/me')).status_code,401)
            self.assertEqual((await anonymous.post('/api/v1/auth/login',json={'email':'RecoveryDemo@example.test','password':'new-test-password-123'})).status_code,200)

    async def test_password_change_revokes_other_sessions(self):
        c,u=await self.client("SecurityA")
        other=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test",headers=MARKER)
        self.clients.append(other)
        r=await other.post("/api/v1/auth/login",json={"email":"securitya@example.test","password":"a-test-password-123"})
        self.assertEqual(r.status_code,200)
        r=await c.post("/api/v1/auth/password",json={"current_password":"bad","new_password":"new-test-password-987"})
        self.assertEqual(r.status_code,401)
        r=await c.post("/api/v1/auth/password",json={"current_password":"a-test-password-123","new_password":"new-test-password-987"})
        self.assertEqual(r.status_code,200,r.text);c.headers["X-CSRF-Token"]=r.json()["csrf"]
        self.assertEqual((await other.get("/api/v1/auth/me")).status_code,401)
        self.assertEqual((await c.get("/api/v1/auth/me")).status_code,200)
        self.assertEqual((await other.post("/api/v1/auth/login",json={"email":"securitya@example.test","password":"a-test-password-123"})).status_code,401)
        self.assertEqual((await other.post("/api/v1/auth/login",json={"email":"securitya@example.test","password":"new-test-password-987"})).status_code,200)

    async def test_scrim_dispute_only_operator_can_resolve(self):
        ca,_=await self.client("DisputeA");cb,_=await self.client("DisputeB");admin,u=await self.client("OperatorA")
        a,b=await self.team(ca,"Disputed one"),await self.team(cb,"Disputed two")
        self.assertEqual((await ca.get("/api/v1/admin/disputes")).status_code,403)
        async with self.sessions() as db:
            user=await db.get(User,u["id"]);user.is_admin=True;await db.commit()
        r=await ca.post("/api/v1/scrims",json={"team_id":a["id"],"opponent_id":b["id"],"starts_at":self.future,"duration_minutes":60,"best_of":3})
        path=f"/api/v1/scrims/{r.json()['id']}";id=r.json()["id"]
        s=(await cb.post(path+"/reply",json={"team_id":b["id"],"expected_version":1,"action":"accept"})).json()
        with patch("app.platform.scrims.now",return_value=s["starts_at"]+1):
            r=await ca.post(path+"/reports",json={"team_id":a["id"],"expected_version":s["version"],"wins_for":2,"wins_against":1})
            r=await cb.post(path+"/reports",json={"team_id":b["id"],"expected_version":r.json()["version"],"wins_for":2,"wins_against":1})
        self.assertEqual(r.json()["status"],"disputed")
        endpoint=f"/api/v1/admin/disputes/{id}/resolve"
        body={"score_a":2,"score_b":1,"reason":"Учебная ручная проверка"}
        self.assertEqual((await ca.post(endpoint,json=body)).status_code,403)
        self.assertEqual(len((await admin.get("/api/v1/admin/disputes")).json()),1)
        r=await admin.post(endpoint,json=body);self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["status"],"completed")
        self.assertEqual(r.json()["resolution"]["reason"],body["reason"])
        self.assertEqual(len(r.json()["reports"]),2)
        self.assertEqual((await admin.get("/api/v1/admin/disputes")).json(),[])
        self.assertEqual((await admin.post(endpoint,json={**body,"score_a":1,"score_b":2})).status_code,409)

    @unittest.skipUnless(os.getenv("SCRIMOPS_TEST_POSTGRES_URL"),"PostgreSQL JSONB test")
    async def test_collector_budgets_and_inactivity_with_postgres(self):
        if not self.admin:self.skipTest("PostgreSQL collector integration")
        from app import collector
        from unittest.mock import AsyncMock
        async with self.sessions.begin() as db:
            # Simulate a legacy queue without new scheduling columns.
            await db.execute(text("CREATE TABLE collector_queue (platform TEXT NOT NULL, puuid TEXT NOT NULL, processed_at TIMESTAMPTZ, added_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(platform,puuid))"))
            await db.execute(text("INSERT INTO collector_queue (platform,puuid) VALUES ('ru','old-seed')"))
        with patch.multiple(collector,SessionLocal=self.sessions,PLATFORM="ru",DAILY_REQUESTS=3,MATCH_TARGET=1,MAX_PATCH_MATCHES=1,MAX_PLAYERS=2,TIMELINE_PERCENT=0,LANE_TIMELINE_PERCENT=0,save_players=AsyncMock()):
            await collector.init_policy();await collector.init_policy()
            await collector.set_state("starting")
            slots=await asyncio.gather(*[collector.reserve_request() for _ in range(8)])
            self.assertEqual(sum(slots),3)
            self.assertFalse(await collector.reserve_request())
            self.assertEqual(await collector.remaining_matches(),1)
            fake=AsyncMock();fake.get.return_value=[{"puuid":"new-1"},{"puuid":"new-2"},{"puuid":"new-3"}]
            self.assertTrue(await collector.seed_players(fake,"ru"))
            self.assertTrue(await collector.seed_players(fake,"ru"))  # rank snapshots refresh even at full queue
            self.assertEqual(fake.get.await_count,2)
            for _ in range(5):await collector.finish_player("old-seed",0)
            async with self.sessions.begin() as db:
                row=(await db.execute(text("SELECT empty_scans,EXTRACT(day FROM(next_check_at-processed_at)) FROM collector_queue WHERE puuid='old-seed'"))).one()
                self.assertEqual(tuple(row),(5,30))
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_queue")),2)
            await collector.finish_player("old-seed",1)
            async with self.sessions.begin() as db:
                self.assertEqual(await db.scalar(text("SELECT empty_scans FROM collector_queue WHERE puuid='old-seed'")),0)
            participants=[{"puuid":"old-seed","championName":"Ahri","championId":103,"win":True,"teamPosition":"MIDDLE"},{"puuid":"not-seeded","championName":"Lux","championId":99,"win":False,"teamPosition":"MIDDLE"}]
            participants.extend({"puuid":f"synthetic-{i}","championName":f"Champion{i}","championId":200+i,"win":i<4,"teamPosition":("TOP","JUNGLE","BOTTOM","UTILITY")[i%4]} for i in range(8))
            fixture={"info":{"participants":participants,"queueId":420,"gameDuration":1800,"gameStartTimestamp":int(datetime.now(timezone.utc).timestamp()*1000),"gameVersion":"16.25.1"}}
            fake.get.side_effect=[["RU_123","RU_124"],fixture]
            self.assertEqual(await collector.collect_player(fake,"europe","old-seed",1),0)
            self.assertEqual(await collector.remaining_matches(),0)
            async with self.sessions.begin() as db:
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_queue")),2)
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_match_archive")),1)
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_pending")),1) # pending ID survives a worker restart
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_queue WHERE puuid='not-seeded'")),0)
                # Old data is not deleted when leaving the rolling window.
                await db.execute(text("UPDATE collector_match_archive SET collected_at=now()-interval '31 days'"))
            self.assertEqual(await collector.remaining_matches(),0)  # actual game patch, not ingestion date
            async with self.sessions.begin() as db:
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_match_archive")),1)

    async def test_rank_quality_priority_and_history_windows(self):
        if not self.admin:self.skipTest("PostgreSQL ranked discovery")
        from app import collector
        from app.tier_store import store_rank_page
        from unittest.mock import AsyncMock
        stamp=int(datetime.now(timezone.utc).timestamp()*1000)
        with patch.multiple(collector,SessionLocal=self.sessions,PLATFORM="ru",HISTORY_DAYS=14,RANK_REFRESH_SECONDS=180,DISCOVERY_EVERY=8):
            await collector.init_policy()
            await collector.set_state("starting")
            async with self.sessions.begin() as db:
                await db.execute(text("""INSERT INTO collector_queue(platform,puuid,seed_tier,added_at)
                    VALUES ('ru','stale','GOLD',now()-interval '1 day'),('ru','fresh','GOLD',now())"""))
                await store_rank_page(db,"ru",[{"puuid":"stale"}],"GOLD","I",stamp-3*86400000)
                await store_rank_page(db,"ru",[{"puuid":"fresh"}],"GOLD","I",stamp-1000)
            self.assertEqual(await collector.next_player(prefer_fresh_rank=True),"fresh")
            async with self.sessions.begin() as db:
                await db.execute(text("UPDATE collector_queue SET next_check_at=now()+interval '1 day' WHERE puuid='fresh'"))
            self.assertEqual(await collector.next_player(prefer_fresh_rank=True),"stale")
            self.assertTrue(collector.rank_page_due(0,420,1,181,180))
            self.assertFalse(collector.rank_page_due(0,450,1,181,180))
            self.assertFalse(collector.rank_page_due(0,420,0,181,180))
            self.assertFalse(collector.rank_page_due(0,420,1,179,180))
            self.assertTrue(collector.rank_page_due(8,450,1,0,180))
            with patch.object(collector,"RANK_REFRESH_SECONDS",0):
                self.assertFalse(collector.rank_page_due(0,420,1,181,180))
            self.assertEqual([collector.ranked_recent_only(i,stride=4) for i in range(1,9)],[True,True,True,False]*2)
            self.assertFalse(collector.ranked_recent_only(1,stride=1))
            self.assertTrue(collector.ranked_recent_only(4,priority=["GOLD"],stride=4))
            riot=AsyncMock();riot.get.return_value=[]
            with patch.object(collector.time,"time",return_value=stamp/1000):
                await collector.discover_matches(riot,"europe","stale",recent_only=True)
            self.assertIn(f"startTime={stamp//1000-2*86400}",riot.get.await_args.args[1])
            async with self.sessions.begin() as db:
                await db.execute(text("UPDATE collector_queue SET last_discovery_at=NULL WHERE puuid='stale'"))
            with patch.object(collector.time,"time",return_value=stamp/1000):
                await collector.discover_matches(riot,"europe","stale",recent_only=False)
            self.assertIn(f"startTime={stamp//1000-14*86400}",riot.get.await_args.args[1])

    async def test_analytics_patch_isolation_on_real_postgres(self):
        if not self.admin:self.skipTest("PostgreSQL analytics integration")
        from app import lol
        import json
        stamp=int(datetime.now(timezone.utc).timestamp()*1000)
        async with self.sessions.begin() as db:
            await lol.ensure_collector_tables(db)
            for version,match_id,win,item in [('16.9.4','RU_OLDPATCH',True,1001),('16.10.1','RU_NEWPATCH',False,2003),('bad-version','RU_UNKNOWN',True,3001)]:
                row={'id':match_id,'game_version':version,'queue_id':420,'duration_seconds':1850,'started_at':stamp,'participants':[{'champion':'Ahri','champion_id':103,'role':'MIDDLE','win':win,'items':[item],'summoner_spells':[4,14]}]}
                payload,stats=lol.pack_collector_match(row)
                await db.execute(text("INSERT INTO collector_match_archive (platform,match_id,payload,stats) VALUES ('ru',:id,:payload,CAST(:stats AS jsonb))"),{'id':match_id,'payload':payload,'stats':json.dumps(stats)})
        from app.tier_store import ensure_tier_tables,refresh_platform
        async with self.sessions.begin() as db:
            await ensure_tier_tables(db)
            await refresh_platform(db,"ru")
        c=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test");self.clients.append(c)
        with patch.dict(os.environ,{'GAME_PROVIDER':'riot'}),patch.object(lol,'SessionLocal',self.sessions):
            v=await c.get('/api/v1/lol/champions/tiers?platform=ru&role=MIDDLE');self.assertEqual(v.status_code,200,v.text);v=v.json()
            self.assertEqual(v['patch'],'16.10');self.assertEqual(v['available_patches'],['16.10','16.9']);self.assertEqual(v['matches_analyzed'],1);self.assertEqual(v['tiers'][0]['win_rate'],0)
            old=(await c.get('/api/v1/lol/champions/tiers?platform=ru&role=MIDDLE&patch=16.9')).json();self.assertEqual(old['tiers'][0]['win_rate'],100)
            for patch_name,item in [('auto',2003),('16.9',1001)]:
                result=await c.get('/api/v1/lol/champions/builds',params={'champion':'Ahri','platform':'ru','role':'MIDDLE','patch':patch_name})
                self.assertEqual(result.status_code,200,result.text);v=result.json();self.assertEqual(v['observations'],1);self.assertEqual(v['sets'][0]['item_ids'],[item]);self.assertEqual(v['spell_observations'],1)

    async def test_tier_pipeline_rank_observations_and_erasure(self):
        if not self.admin:self.skipTest("PostgreSQL materialized tier pipeline")
        from app import lol
        from app.tier_store import ensure_tier_tables,store_rank_page,project_match,refresh_platform,read_tiers,indexed_build_matches
        from app.tier_engine import RANK_WINDOW_MS
        from app.riot_erasure import erase
        import json
        stamp=int(datetime.now(timezone.utc).timestamp()*1000)
        async with self.sessions.begin() as db:
            await lol.ensure_collector_tables(db);await ensure_tier_tables(db)
            # One request/page provides two official identities; a stale rank never gets assigned.
            await store_rank_page(db,"ru",[{"puuid":"gold"},{"puuid":"gold2"}],"GOLD","II",stamp)
            await store_rank_page(db,"ru",[{"puuid":"old"}],"DIAMOND","I",stamp-RANK_WINDOW_MS-500)
            row={"id":"RU_700","game_version":"16.25.1","queue_id":420,"duration_seconds":1800,"started_at":stamp,"bans":[103,103,99],
              "participants":[{"puuid":"gold","identity_visible":True,"champion_id":103,"champion":"Ahri","role":"MIDDLE","win":True,"items":[1001]},
                {"puuid":"new","identity_visible":True,"champion_id":26,"champion":"Zilean","role":"UTILITY","win":False,"items":[2003]},
                {"puuid":"old","identity_visible":True,"champion_id":99,"champion":"Lux","role":"MIDDLE","win":False,"items":[1001]}]}
            payload,stats=lol.pack_collector_match(row)
            await db.execute(text("INSERT INTO collector_match_archive(platform,match_id,payload,stats) VALUES ('ru','RU_700',:payload,CAST(:stats AS jsonb))"),{"payload":payload,"stats":json.dumps(stats)})
            self.assertTrue(await project_match(db,"ru","RU_700",row))
            self.assertFalse(await project_match(db,"ru","RU_700",row))
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM tier_observation WHERE ranked_tier='GOLD'")),1)
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM tier_observation WHERE ranked_tier='DIAMOND'")),0)
            await store_rank_page(db,"ru",[{"puuid":"new"}],"EMERALD","IV",stamp+100)
            await refresh_platform(db,"ru")
            all_rows=await read_tiers(db,"ru","auto","ALL","ALL")
            gold=await read_tiers(db,"ru","auto","GOLD","ALL")
            emerald=await read_tiers(db,"ru","auto","EMERALD_PLUS","ALL")
            self.assertEqual(all_rows["observations"],3)
            self.assertEqual(gold["observations"],1);self.assertEqual(gold["tiers"][0]["champion"],"Ahri")
            self.assertIsNone(gold["tiers"][0]["ban_rate"])
            self.assertEqual(emerald["tiers"][0]["champion"],"Zilean")
            self.assertEqual(all_rows["matches_analyzed"],1)
            _,_,matches,slots,_=await indexed_build_matches(db,"ru","auto","EMERALD_PLUS","Zilean","UTILITY")
            self.assertEqual(len(matches),1);self.assertEqual(slots["RU_700"],{1})
            _,_,matches,_,_=await indexed_build_matches(db,"ru","auto","GOLD","Zilean","UTILITY")
            self.assertEqual(matches,[])
        # Operator erasure cascades normalized observations and invalidates published snapshots.
        await erase({"puuid":"gold","game_name":"Gold","tag_line":"TAG"},True,self.sessions)
        async with self.sessions.begin() as db:
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM tier_observation")),0)
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM tier_snapshot")),0)
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_rank_snapshots WHERE puuid='gold'")),0)

    async def test_rank_season_guard_projection_backfill_and_upgrade(self):
        if not self.admin:self.skipTest("PostgreSQL rank-season isolation")
        import importlib.util
        import json
        from pathlib import Path
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        from app import lol
        from app.rank_season import RANK_RESET_GUARD_FROM as before,RANK_RESET_GUARD_UNTIL as after
        from app.tier_store import (ensure_tier_tables,store_rank_page,project_match,
                                    refresh_platform,read_tiers)
        hour=3600000
        async def rank(db,pid,tier,stamp):
            await store_rank_page(db,"ru",[{"puuid":pid}],tier,"IV",stamp)
        async def match(db,mid,pid,stamp,patch):
            row={"id":mid,"game_version":patch,"queue_id":420,"duration_seconds":1800,
                 "started_at":stamp,"participants":[{"puuid":pid,"identity_visible":True,
                 "champion_id":26,"champion":"Zilean","role":"UTILITY","win":True}]}
            payload,stats=lol.pack_collector_match(row)
            await db.execute(text("""INSERT INTO collector_match_archive(platform,match_id,payload,stats)
                VALUES ('ru',:id,:payload,CAST(:stats AS jsonb))"""),
                {"id":mid,"payload":payload,"stats":json.dumps(stats)})
            self.assertTrue(await project_match(db,"ru",mid,row))
        async def ranks(db):
            return dict((await db.execute(text("SELECT match_id,ranked_tier FROM tier_observation"))).all())
        expected={"RU_pre":"DIAMOND","RU_post":"IRON","RU_ambiguous":None,
                  "RU_late_old":"GOLD","RU_late_new":"BRONZE"}
        async with self.sessions.begin() as db:
            await lol.ensure_collector_tables(db);await ensure_tier_tables(db)
            # Closer observations inside the uncertain window must not
            # suppress the nearest valid observation on the correct side.
            await rank(db,"pre","DIAMOND",before-8*hour)
            await rank(db,"pre","IRON",before+hour)
            await match(db,"RU_pre","pre",before-hour,"16.24.1")
            await rank(db,"post","DIAMOND",after-hour)
            await rank(db,"post","IRON",after+8*hour)
            await match(db,"RU_post","post",after+hour,"17.1.1")
            await rank(db,"ambiguous","MASTER",before-2*hour)
            await match(db,"RU_ambiguous","ambiguous",before,"16.24.1")
            # Backfill after the match is already stored, including much
            # closer but untrusted observations.
            await match(db,"RU_late_old","late_old",before-hour,"16.24.1")
            await rank(db,"late_old","IRON",before+hour)
            self.assertIsNone((await ranks(db))["RU_late_old"])
            await rank(db,"late_old","GOLD",before-8*hour)
            await rank(db,"late_old","IRON",before+6*hour)
            await match(db,"RU_late_new","late_new",after+hour,"17.1.1")
            await rank(db,"late_new","MASTER",after-hour)
            self.assertIsNone((await ranks(db))["RU_late_new"])
            await rank(db,"late_new","BRONZE",after+8*hour)
            await rank(db,"ambiguous","IRON",before+hour)
            self.assertEqual(await ranks(db),expected)
            await refresh_platform(db,"ru")
            self.assertEqual((await read_tiers(db,"ru","16.24","ALL","ALL"))["observations"],3)
            self.assertEqual((await read_tiers(db,"ru","16.24","IRON","ALL"))["observations"],0)
            self.assertEqual((await read_tiers(db,"ru","17.1","IRON","ALL"))["observations"],1)
            # Emulate an older binary having written incorrect rank associations.
            await db.execute(text("""UPDATE tier_observation SET ranked_tier='MASTER',rank_distance=1
                WHERE match_id IN ('RU_pre','RU_post','RU_ambiguous','RU_late_old','RU_late_new')"""))
            await db.execute(text("""INSERT INTO tier_dirty(platform,patch)
                VALUES ('ru','16.24'),('ru','17.1') ON CONFLICT DO NOTHING"""))
            await refresh_platform(db,"ru")
            self.assertEqual((await read_tiers(db,"ru","16.24","MASTER","ALL"))["observations"],3)
            # Execute the real production migration using this test schema.
            path=Path(__file__).resolve().parents[1]/"alembic/versions/030_rank_season_guard.py"
            spec=importlib.util.spec_from_file_location("rank_season_migration",path)
            migration=importlib.util.module_from_spec(spec);spec.loader.exec_module(migration)
            def upgrade(conn):
                with Operations.context(MigrationContext.configure(conn)):
                    migration.upgrade()
            connection=await db.connection()
            await connection.run_sync(upgrade)
            self.assertEqual(await ranks(db),expected)
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_match_archive")),5)
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM tier_dirty")),2)
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM tier_snapshot WHERE rank_filter<>'ALL'")),0)
            await refresh_platform(db,"ru")
            self.assertEqual((await read_tiers(db,"ru","16.24","DIAMOND","ALL"))["observations"],1)
            self.assertEqual((await read_tiers(db,"ru","17.1","MASTER","ALL"))["observations"],0)
            self.assertEqual((await read_tiers(db,"ru","17.1","ALL","ALL"))["observations"],2)
            newest=await read_tiers(db,"ru","auto","DIAMOND","UTILITY")
            self.assertEqual(newest["patch"],"17.1")
            self.assertEqual(newest["available_patches"],["17.1","16.24"])
            self.assertEqual(newest["tiers"],[])
            older=await read_tiers(db,"ru","16.24","DIAMOND","UTILITY")
            self.assertEqual(older["patch"],"16.24")
            self.assertEqual(older["tiers"][0]["champion"],"Zilean")
            self.assertEqual(older["observations"],1)


    async def test_hidden_rank_correlation_is_never_projected(self):
        if not self.admin:self.skipTest("PostgreSQL hidden rank isolation")
        import json
        from app import lol
        from app.tier_store import ensure_tier_tables,store_rank_page,project_match,refresh_platform,read_tiers
        stamp=int(datetime.now(timezone.utc).timestamp()*1000)
        async with self.sessions.begin() as db:
            await lol.ensure_collector_tables(db);await ensure_tier_tables(db)
            players=[{"puuid":"hidden","identity_visible":False,"game_name":"Former","tag_line":"TAG","champion_id":254,"champion":"Vi","role":"JUNGLE","win":True},
                     {"puuid":"visible","identity_visible":True,"champion_id":64,"champion":"LeeSin","role":"JUNGLE","win":False}]
            await store_rank_page(db,"ru",[{"puuid":"hidden"},{"puuid":"visible"}],"GOLD","I",stamp)
            match={"id":"RU_4242","queue_id":420,"game_version":"16.24.1","started_at":stamp,"duration_seconds":1200,"participants":players}
            blob,stats=lol.pack_collector_match(match)
            await db.execute(text("INSERT INTO collector_match_archive(platform,match_id,payload,stats) VALUES ('ru','RU_4242',:payload,CAST(:stats AS jsonb))"),{"payload":blob,"stats":json.dumps(stats)})
            self.assertTrue(await project_match(db,"ru","RU_4242",match))
            await store_rank_page(db,"ru",[{"puuid":"hidden"}],"DIAMOND","I",stamp+100)
            await refresh_platform(db,"ru")
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM tier_observation WHERE champion='Vi' AND puuid IS NOT NULL")),0)
            ranked=await read_tiers(db,"ru","auto","GOLD","ALL")
            self.assertEqual([x["champion"] for x in ranked["tiers"]],["LeeSin"])
            aggregate=await read_tiers(db,"ru","auto","ALL","ALL")
            self.assertEqual({x["champion"] for x in aggregate["tiers"]},{"LeeSin","Vi"})

    async def test_aram_seeds_expand_privately_and_mayhem_never_queries(self):
        if not self.admin:self.skipTest("PostgreSQL mode collection")
        from app import collector
        from app.riot_erasure import erase
        from unittest.mock import AsyncMock
        stamp=int(datetime.now(timezone.utc).timestamp()*1000)
        with patch.multiple(collector,SessionLocal=self.sessions,PLATFORM="ru",TIMELINE_PERCENT=0,LANE_TIMELINE_PERCENT=0,ARAM_MAX_PLAYERS=9):
            await collector.init_policy()
            await collector.set_state("starting")
            async with self.sessions.begin() as db:
                await db.execute(text("INSERT INTO collector_queue(platform,puuid) VALUES ('ru','seed')"))
                await db.execute(text("INSERT INTO collector_pending(platform,match_id,seed_puuid,queue_id) VALUES ('ru','RU_152','seed',2400)"))
            fake=AsyncMock()
            fake.get.side_effect=[["RU_151"]]
            self.assertEqual(await collector.discover_matches(fake,"europe","seed",queue_id=450),1)
            self.assertEqual(await collector.discover_matches(fake,"europe","seed",queue_id=2400),0)
            self.assertEqual(await collector.drain_pending(fake,"europe",1,queue_id=2400),1)
            self.assertEqual(fake.get.await_count,1)
            self.assertIn("queue=450",fake.get.await_args_list[0].args[1])
            self.assertEqual(collector.ACTIVE_QUEUES,{420,450})
            self.assertIsNone(await collector.next_player(queue_id=450))
            self.assertIsNotNone(await collector.next_player(queue_id=420))
            players=[{"puuid":"seed" if i==0 else f"p{i}","championId":i+1,"championName":f"C{i}","win":i<5,"teamPosition":"",
                      "riotIdGameName":f"Player{i}" if i!=9 else "", "riotIdTagline":"TAG" if i!=9 else ""} for i in range(10)]
            fake.get.side_effect=[{"info":{"queueId":450,"gameDuration":1800,"gameStartTimestamp":stamp,"gameVersion":"16.24.1","participants":players}}]
            self.assertEqual(await collector.drain_pending(fake,"europe",1,queue_id=450),0)
            async with self.sessions.begin() as db:
                self.assertEqual(await db.scalar(text("SELECT queue_id FROM collector_pending")),2400)
                self.assertEqual(await db.scalar(text("SELECT queue_id FROM tier_match")),450)
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_mode_scan")),1)
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_aram_seed")),9)
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_aram_seed WHERE puuid='p9'")),0)
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_queue")),1)
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM tier_observation WHERE puuid IS NOT NULL")),0)
                # Pool is bounded; new participants don't displace unscanned seeds.
                self.assertEqual(await collector.add_aram_seeds(db,{"queue_id":450,"participants":[{"puuid":"extra","identity_visible":True}]}),0)
            next_id=await collector.next_player(queue_id=450)
            self.assertIn(next_id,{f"p{i}" for i in range(1,9)})
            fake.get.side_effect=[["RU_153"]]
            self.assertEqual(await collector.discover_matches(fake,"europe",next_id,queue_id=450),1)
            async with self.sessions.begin() as db:
                self.assertIsNotNone(await db.scalar(text("SELECT last_discovery_at FROM collector_aram_seed WHERE puuid=:p"),{"p":next_id}))
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_queue")),1)
            removed=await erase({"puuid":next_id},True,self.sessions)
            self.assertEqual(removed["collector_aram_seed"],1)
            self.assertEqual(removed["collector_pending"],1)
            async with self.sessions.begin() as db:
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_aram_seed WHERE puuid=:p"),{"p":next_id}),0)

    async def test_arena_scout_uses_shared_budget_persists_matches_and_stops_on_denial(self):
        if not self.admin:self.skipTest("PostgreSQL Arena experimental discovery")
        import httpx
        from app import collector,arena_discovery as arena
        from unittest.mock import AsyncMock
        from test_arena_discovery import sample
        from app.riot_erasure import erase
        with patch.object(collector,"SessionLocal",self.sessions):
            await collector.init_policy()
        async with self.sessions.begin() as db:
            await db.execute(text("INSERT INTO collector_queue(platform,puuid) VALUES ('ru','seed')"))
        client=AsyncMock()
        reserve=AsyncMock(return_value=True)
        gate=AsyncMock();observe=AsyncMock();retry=AsyncMock()
        scout=arena.ArenaProbe(self.sessions,"ru","ru","europe",client,reserve)
        with patch.multiple(arena,wait_for_slot=gate,observe_limits=observe,record_retry=retry):
            client.get.return_value=httpx.Response(200,json=["RU_1700"])
            await scout.step()
            self.assertEqual(reserve.await_count,1)
            self.assertIn("queue=1700",client.get.await_args.args[0])
            async with self.sessions.begin() as db:
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM arena_probe_pending")),1)
                await db.execute(text("UPDATE arena_probe_state SET next_run=now()"))
            client.get.return_value=httpx.Response(200,json={"info":sample(size=2,teams=4,queue=1700)})
            await scout.step()
            async with self.sessions.begin() as db:
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM arena_match")),1)
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM arena_probe_pending")),0)
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_match_archive")),0)
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM tier_match")),0)
                self.assertEqual(await db.scalar(text("SELECT count(*) FROM arena_probe_scan WHERE observed")),8)
                await db.execute(text("UPDATE arena_probe_state SET next_run=now()"))
            client.get.return_value=httpx.Response(429,headers={"Retry-After":"9"})
            await scout.step()
            self.assertEqual(retry.await_count,1)
            async with self.sessions.begin() as db:
                self.assertFalse(await db.scalar(text("SELECT blocked FROM arena_probe_state")))
                await db.execute(text("UPDATE arena_probe_state SET next_run=now()"))
            client.get.return_value=httpx.Response(403)
            await scout.step()
            n=client.get.await_count
            self.assertEqual(n,4)
            self.assertEqual(gate.await_count,n);self.assertEqual(reserve.await_count,n)
            async with self.sessions.begin() as db:
                self.assertTrue(await db.scalar(text("SELECT blocked FROM arena_probe_state")))
                self.assertEqual(await db.scalar(text("SELECT http_status FROM arena_probe_state")),403)
                # Regular Ranked/ARAM worker state is not changed by the probe.
                await db.execute(text("UPDATE arena_probe_state SET next_run=now()"))
            # A new scout instance must not retry a persisted access denial.
            await arena.ArenaProbe(self.sessions,"ru","ru","europe",client,reserve).step()
            self.assertEqual(client.get.await_count,n)
        from app import lol
        with patch.object(lol,"SessionLocal",self.sessions):
            state=await lol.collector_status(lol.Platform.ru)
            self.assertEqual(state["arena_matches"],1)
            self.assertEqual(state["arena_state"],"access_stopped")
            self.assertEqual(state["arena_http_status"],403)
            self.assertEqual(state["matches"],0)
        result=await erase({"puuid":"P1"},True,self.sessions)
        self.assertEqual(result["arena_match"],1)
        self.assertEqual(result["arena_probe_scan"],1)
        async with self.sessions.begin() as db:
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM arena_match")),0)

    async def test_independent_aram_modes_and_ranked_snapshots(self):
        if not self.admin:self.skipTest("PostgreSQL mode isolation")
        import json
        from app import lol,collector
        from app.tier_store import ensure_tier_tables,project_match,refresh_platform,read_tiers,store_rank_page,indexed_build_matches
        stamp=int(datetime.now(timezone.utc).timestamp()*1000)
        async with self.sessions.begin() as db:
            await lol.ensure_collector_tables(db);await ensure_tier_tables(db)
            await store_rank_page(db,"ru",[{"puuid":"p0"}],"GOLD","I",stamp)
            for queue,mid,version,vi_win in [(420,"RU_1","16.24.1",False),(450,"RU_2","16.24.1",True),(2400,"RU_3","16.24.1",False),(450,"RU_4","16.25.1",True)]:
                participants=[{"puuid":f"p{i}","identity_visible":True,"champion_id":254 if i==0 else i,"champion":"Vi" if i==0 else f"C{i}",
                               "role":"JUNGLE" if queue==420 else "", "win":(i<5)==vi_win} for i in range(10)]
                match={"id":mid,"queue_id":queue,"game_version":version,"started_at":stamp,"duration_seconds":1200,"participants":participants,"bans":[254]}
                payload,stats=lol.pack_collector_match(match)
                await db.execute(text("INSERT INTO collector_match_archive(platform,match_id,payload,stats) VALUES ('ru',:id,:payload,CAST(:stats AS jsonb))"),{"id":mid,"payload":payload,"stats":json.dumps(stats)})
                self.assertTrue(await project_match(db,"ru",mid,match))
            await store_rank_page(db,"ru",[{"puuid":"p1"}],"EMERALD","I",stamp)
            await refresh_platform(db,"ru")
            for queue,expected,patch_name in [(420,0,"16.24"),(450,100,"16.25"),(2400,0,"16.24")]:
                result=await read_tiers(db,"ru","auto","ALL","ALL",queue)
                vi=next(x for x in result["tiers"] if x["champion"]=="Vi")
                self.assertEqual(result["patch"],patch_name)
                self.assertEqual(vi["win_rate"],expected)
                self.assertEqual(result["matches_analyzed"],1)
                if queue!=420:
                    self.assertEqual(vi["role"],"ARAM");self.assertIsNone(vi["ban_rate"])
                    self.assertEqual(result["observations"],10)
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM tier_observation o JOIN tier_match m USING(platform,match_id) WHERE m.queue_id<>420 AND o.ranked_tier IS NOT NULL")),0)
            from app.tier_store import collector_coverage
            coverage=await collector_coverage(db,"ru")
            self.assertEqual(coverage["ranked"]["patch"],"16.24")
            self.assertEqual(coverage["ranked"]["observations"],10)
            self.assertEqual(coverage["ranked"]["known_rank_observations"],2)
            self.assertEqual(coverage["ranked"]["known_rank_percent"],20.0)
            self.assertEqual(coverage["ranked"]["ranks"]["GOLD"]["observations"],1)
            self.assertEqual(coverage["ranked"]["groups"]["EMERALD_PLUS"]["observations"],1)
            self.assertEqual(coverage["aram"]["patch"],"16.25")
            self.assertEqual(coverage["aram"]["observations"],10)
            self.assertNotIn("known_rank_observations",coverage["aram"])
            _,_,matches,_,_=await indexed_build_matches(db,"ru","auto","ALL","Vi","ALL")
            self.assertEqual([m["id"] for m in matches],["RU_1"])
        with patch.object(collector,"SessionLocal",self.sessions):
            self.assertEqual(await collector.patch_plan(450),(collector.ARAM_TARGET-1,[]))
            self.assertEqual(await collector.patch_plan(2400),(0,[]))
        c=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test");self.clients.append(c)
        with patch.dict(os.environ,{"GAME_PROVIDER":"riot"}),patch.object(lol,"SessionLocal",self.sessions):
            for mode in ("ranked","aram","aram_mayhem"):
                result=await c.get("/api/v1/lol/champions/tiers",params={"mode":mode})
                self.assertEqual(result.status_code,200,result.text);self.assertEqual(result.json()["mode"],mode)
                if mode=="aram_mayhem":
                    self.assertEqual(result.json()["source"],"riot_unavailable")
                    self.assertEqual(result.json()["tiers"],[])
                    self.assertEqual(result.json()["matches_analyzed"],0)
            self.assertEqual((await c.get("/api/v1/lol/champions/tiers?mode=aram&rank=GOLD")).status_code,422)
            self.assertEqual((await c.get("/api/v1/lol/champions/tiers?mode=aram_mayhem&role=TOP")).status_code,422)
        with patch.dict(os.environ,{"GAME_PROVIDER":"demo"}):
            result=(await c.get("/api/v1/lol/champions/tiers?mode=aram_mayhem")).json()
            self.assertTrue(result["synthetic"]);self.assertEqual(result["source"],"demo")
            self.assertTrue(all(x["role"]=="ARAM" for x in result["tiers"]))

    async def test_lane_metrics_live_snapshot_backfill_and_erasure(self):
        if not self.admin:self.skipTest("PostgreSQL lane integration")
        from app import collector,lol
        from app.lane_metrics import decode_lane,store_lane_sample,LANE_BUCKET_SQL
        from app.purchase_features import sampled
        from app.tier_store import ensure_tier_tables,store_rank_page,project_match,refresh_platform,read_tiers,champion_lane_stats,collector_coverage
        from test_lane_metrics import fixture
        from unittest.mock import AsyncMock
        import json
        stamp=int(datetime.now(timezone.utc).timestamp()*1000)
        fake=AsyncMock()
        async with self.sessions.begin() as db:
            await lol.ensure_collector_tables(db);await ensure_tier_tables(db)
            await store_rank_page(db,"ru",[{"puuid":"fixture-0"}],"GOLD","I",stamp)
            for i in range(31):
                mid=f"RU_{3000+i}"
                match,timeline=fixture(mid);match["started_at"]=stamp+i
                payload,stats=lol.pack_collector_match(match)
                await db.execute(text("INSERT INTO collector_match_archive(platform,match_id,payload,stats) VALUES ('ru',:id,:payload,CAST(:stats AS jsonb))"),{"id":mid,"payload":payload,"stats":json.dumps(stats)})
                self.assertTrue(await project_match(db,"ru",mid,match))
                bucket=await db.scalar(text(f"SELECT {LANE_BUCKET_SQL} FROM tier_match m WHERE m.match_id=:mid"),{"mid":mid})
                self.assertEqual(bucket<15,sampled(mid,15))
                if i<30:
                    self.assertEqual(await store_lane_sample(db,"ru",mid,decode_lane(match,timeline)),10)
                    self.assertEqual(await store_lane_sample(db,"ru",mid,decode_lane(match,timeline)),0)
            await refresh_platform(db,"ru")
            tiers=await read_tiers(db,"ru","16.24","GOLD","TOP")
            row=tiers["tiers"][0]
            self.assertEqual(row["games"],31)
            self.assertEqual(row["lane_games"],30)
            self.assertEqual(row["lane_win_rate"],100)
            self.assertEqual(row["lane_gold_diff"],300)
            self.assertIsNone(row["tier"]) # Existing tier threshold is not changed.
            lane=await champion_lane_stats(db,"ru","16.24","GOLD","Champion0","TOP","Champion5")
            self.assertEqual(lane[0]["lane_games"],30)
            self.assertEqual(await champion_lane_stats(db,"ru","16.24","GOLD","Champion0","TOP","Champion6"),[])
            coverage=await collector_coverage(db,"ru")
            self.assertEqual(coverage["ranked"]["lane_observations"],300)
            self.assertEqual(coverage["ranked"]["lane_rated"],10)
        fake.get.return_value=fixture("RU_3030")[1]
        with patch.multiple(collector,SessionLocal=self.sessions,PLATFORM="ru",LANE_TIMELINE_PERCENT=100,LANE_BACKFILL_SECONDS=180,
                            is_suppressed=AsyncMock(return_value=False)):
            self.assertTrue(await collector.backfill_lane(fake,"europe"))
            self.assertFalse(await collector.backfill_lane(fake,"europe"))
        fake.get.assert_awaited_once()
        async with self.sessions.begin() as db:
            await refresh_platform(db,"ru")
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM lane_observation")),310)
        with patch.dict(os.environ,{"GAME_PROVIDER":"riot"}),patch.object(lol,"SessionLocal",self.sessions):
            state=await lol.collector_status(lol.Platform.ru)
            self.assertEqual(state["coverage"]["ranked"]["lane_observations"],310)
            client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test");self.clients.append(client)
            result=await client.get("/api/v1/lol/champions/builds?champion=Champion0&role=TOP&rank=GOLD&opponent=Champion5&patch=16.24")
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()["lane"][0]["lane_games"],31)
        async with self.sessions.begin() as db:
            await db.execute(text("DELETE FROM collector_match_archive WHERE platform='ru' AND match_id='RU_3030'"))
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM lane_observation")),300)
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM lane_match_sample")),30)

    async def test_sampled_timeline_feature_ingestion_and_build_api(self):
        if not self.admin:self.skipTest("PostgreSQL timeline integration")
        from app import collector,lol
        from unittest.mock import AsyncMock
        import json
        stamp=int(datetime.now(timezone.utc).timestamp()*1000)
        match_id='RU_TIMELINE'
        info={'gameVersion':'16.10.1','gameStartTimestamp':stamp,'queueId':420,'participants':[{'participantId':1,'championName':'Ahri','teamPosition':'MIDDLE','win':True}]}
        def item(cost,tags=()):return {'gold':{'total':cost,'purchasable':True},'maps':{'11':True},'tags':list(tags)}
        items={'1056':item(400),'2003':item(50,['Consumable']),'3020':item(1100,['Boots']),'3001':item(2700),'3002':item(2900),'3003':item(3100)}
        events=[{'participantId':1,'timestamp':t,'type':'ITEM_PURCHASED','itemId':i} for t,i in [(500,1056),(600,2003),(600000,3020),(800000,3001),(900000,3002),(1000000,3003)]]
        fake=AsyncMock();fake.get.return_value={'info':{'frames':[{'events':events}]}}
        row={'id':match_id,'game_version':'16.10.1','queue_id':420,'duration_seconds':1850,'started_at':stamp,'participants':[{'champion':'Ahri','champion_id':103,'role':'MIDDLE','win':True,'items':[3001,3020,3002]}]}
        payload,stats=lol.pack_collector_match(row)
        async with self.sessions.begin() as db:
            await lol.ensure_collector_tables(db)
            await db.execute(text("INSERT INTO collector_match_archive (platform,match_id,payload,stats) VALUES ('ru',:id,:payload,CAST(:stats AS jsonb))"),{'id':match_id,'payload':payload,'stats':json.dumps(stats)})
        with patch.multiple(collector,SessionLocal=self.sessions,PLATFORM='ru',TIMELINE_PERCENT=100,patch_items=AsyncMock(return_value=items)):
            await collector.collect_timeline(fake,'europe',match_id,info)
        fake.get.assert_awaited_once()
        async with self.sessions.begin() as db:
            self.assertEqual(await db.scalar(text("SELECT count(*) FROM collector_timeline_features")),1)
        c=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test");self.clients.append(c)
        with patch.dict(os.environ,{'GAME_PROVIDER':'riot'}),patch.object(lol,'SessionLocal',self.sessions):
            outcome=await c.get('/api/v1/lol/champions/builds?champion=Ahri&platform=ru&role=MIDDLE&patch=16.10')
            self.assertEqual(outcome.status_code,200,outcome.text)
            v=outcome.json()['timeline'];self.assertEqual(v['timeline_matches'],1);self.assertEqual(v['starters'][0]['item_ids'],[1056,2003]);self.assertEqual(v['cores'][0]['item_ids'],[3020,3001,3002]);self.assertEqual(v['cores'][0]['optional'][0]['items'][0]['item_id'],3003)

    async def test_observed_builds_reads_real_postgres_archive(self):
        import json
        import time
        from app.lol import ensure_collector_tables,pack_collector_match
        m={"id":"RU_demo_1","queue_id":420,"duration_seconds":1800,"started_at":int(time.time()*1000),"participants":[
                {"champion":"Ahri","champion_id":103,"role":"MIDDLE","team_id":100,"win":True,"items":[6655,3020,4645,3157,0,0,3364]},{"champion":"Annie","champion_id":1,"role":"MIDDLE","team_id":200,"win":False,"items":[1001]}]}
        payload,stats=pack_collector_match(m)
        async with self.sessions.begin() as db:
            await ensure_collector_tables(db)
            await db.execute(text("INSERT INTO collector_match_archive (platform,match_id,payload,stats) VALUES (:p,:id,:payload,CAST(:stats AS jsonb))"),
                {"p":"ru","id":m["id"],"payload":payload,"stats":json.dumps(stats)})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as c:
            with patch.dict(os.environ,{"GAME_PROVIDER":"riot"}), patch("app.lol.SessionLocal",self.sessions):
                r=await c.get("/api/v1/lol/champions/builds?champion=Ahri&platform=ru&role=MIDDLE")
                self.assertEqual(r.status_code,200,r.text);v=r.json();self.assertEqual(v["source"],"stored_matches")
                self.assertEqual(v["observations"],1);self.assertEqual(v["sets"][0]["item_ids"],[3020,3157,4645,6655])
                pair=await c.get('/api/v1/lol/champions/builds?champion=Ahri&platform=ru&role=MIDDLE&opponent=Annie')
                self.assertEqual(pair.status_code,200);self.assertEqual(pair.json()['matchup_observations'],1);self.assertEqual(pair.json()['sets'][0]['item_ids'],[3020,3157,4645,6655])
