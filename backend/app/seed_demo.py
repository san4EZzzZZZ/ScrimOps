"""Opt-in local fixture data; never overwrites an existing password or Riot data."""
from __future__ import annotations
import asyncio
from getpass import getpass
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from app import demo
from app.database import SessionLocal, engine
from app.platform.auth import hasher
from app.platform.db import init_schema
from app.platform.models import User, Team, Membership, Listing, Scrim, Proposal, Tournament, Entry, now

async def main():
    if not demo.enabled():
        raise SystemExit("Команда доступна только при GAME_PROVIDER=demo")
    await init_schema()
    async with SessionLocal() as db:
        specs=[("atlas-demo@example.test","AtlasDemo","DEMO Night Howl","TOP"),
               ("raven-demo@example.test","RavenDemo","DEMO Ember","MIDDLE")]
        existing=[await db.scalar(select(User).where(User.email==email)) for email,_,_,_ in specs]
        if any(user is None for user in existing):
            password=getpass("Пароль для новых учебных аккаунтов (не менее 10 символов): ")
            if len(password)<10 or len(password)>128:raise SystemExit("Нужен пароль длиной 10–128 символов")
            encoded=await run_in_threadpool(hasher.hash,password)
        teams=[]
        for user,(email,handle,name,position) in zip(existing,specs):
            if not user:
                if await db.scalar(select(User.id).where(User.handle==handle.casefold())):
                    raise SystemExit("Имя учебного аккаунта уже занято. Ничего не изменено.")
                user=User(email=email,handle=handle.casefold(),display_name=handle,password_hash=encoded)
                db.add(user);await db.flush()
            team=await db.scalar(select(Team).where(Team.slug==name.casefold()))
            if team and team.captain_id!=user.id:
                raise SystemExit("Учебная команда уже принадлежит другому пользователю. Ничего не изменено.")
            if team is None:
                team=Team(name=name,slug=name.casefold(),platform="ru",description="Учебный состав ScrimOps",captain_id=user.id)
                db.add(team);await db.flush()
                db.add(Membership(team_id=team.id,user_id=user.id,position=position,role="captain"))
            if await db.get(Listing,user.id) is None:
                db.add(Listing(user_id=user.id,platform="ru",position=position,rank="Учебный",
                               riot_id="Raven#RU1" if position=="MIDDLE" else "Atlas#NH1",
                               availability="19:00–22:00",description="Вымышленный учебный игрок"))
            teams.append(team)
        a,b=teams
        if await db.scalar(select(Scrim.id).where(Scrim.team_a_id==a.id,Scrim.team_b_id==b.id)) is None:
            s=Scrim(team_a_id=a.id,team_b_id=b.id,best_of=3,starts_at=now()+7200,
                    duration_minutes=90,proposed_by=a.id)
            db.add(s);await db.flush()
            db.add(Proposal(scrim_id=s.id,version=1,team_id=a.id,starts_at=s.starts_at,duration_minutes=90))
        t=await db.scalar(select(Tournament).where(Tournament.name=="DEMO Winter Cup",Tournament.organizer_id==a.captain_id))
        if t is None:
            t=Tournament(name="DEMO Winter Cup",platform="ru",description="Учебный турнир с ручной сверкой счёта.",
                         organizer_id=a.captain_id,starts_at=now()+86400,capacity=2,best_of=1,demo_mode=True)
            db.add(t);await db.flush()
            db.add_all([Entry(tournament_id=t.id,team_id=team.id,status="admitted") for team in teams])
        await db.commit()
    await engine.dispose()
    print("Учебные аккаунты: atlas-demo@example.test, raven-demo@example.test.")
    print("Профиль для гостевого поиска: Raven#RU1, RU. Существующие пароли не заменены.")

if __name__=="__main__":
    asyncio.run(main())
