"""Local single-elimination tournaments with organizer-approved scores."""
from __future__ import annotations
from datetime import datetime
from typing import Literal
import math
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, func
from .auth import DB, Reader, Writer
from .models import Tournament, TournamentMatch, Entry, Team, User, now
from .teams import Platform, captain, alert
from .scrims import valid_score

router=APIRouter(prefix="/api/v1/tournaments",tags=["Турниры"])


class Create(BaseModel):
    name: str=Field(min_length=3,max_length=64)
    platform: Platform
    description: str=Field(default="",max_length=500)
    starts_at: datetime
    capacity: Literal[2,4,8]
    best_of: Literal[1,3,5]

    @field_validator("starts_at")
    @classmethod
    def timezone_required(cls,v):
        if v.tzinfo is None or v.utcoffset() is None:raise ValueError("Укажите часовой пояс")
        return v


class Enter(BaseModel):
    team_id: str


class Score(BaseModel):
    score_a: int=Field(ge=0,le=3)
    score_b: int=Field(ge=0,le=3)


async def find(db: DB,id: str,lock: bool=False):
    stmt=select(Tournament).where(Tournament.id==id)
    if lock:stmt=stmt.with_for_update()
    t=await db.scalar(stmt)
    if not t:raise HTTPException(404,"Турнир не найден")
    return t


async def organizer(db: DB,id: str,user: User):
    t=await find(db,id,True)
    if t.organizer_id!=user.id:raise HTTPException(403,"Действие доступно организатору")
    return t


async def render(db: DB,t: Tournament):
    entries=(await db.execute(select(Entry,Team).join(Team,Team.id==Entry.team_id).
              where(Entry.tournament_id==t.id).order_by(Entry.created_at,Entry.team_id))).all()
    names={team.id:team.name for _,team in entries}
    matches=(await db.scalars(select(TournamentMatch).where(TournamentMatch.tournament_id==t.id).
              order_by(TournamentMatch.round_number,TournamentMatch.slot))).all()
    def side(id):return {"id":id,"name":names[id]} if id else None
    return {"id":t.id,"name":t.name,"platform":t.platform,"description":t.description,
            "organizer_id":t.organizer_id,"status":t.status,"starts_at":t.starts_at,
            "capacity":t.capacity,"best_of":t.best_of,
            "entries":[{"id":team.id,"name":team.name} for _,team in entries],
            "matches":[{"id":m.id,"round":m.round_number,"slot":m.slot,"team_a":side(m.team_a_id),
                        "team_b":side(m.team_b_id),"score_a":m.score_a,"score_b":m.score_b,
                        "winner_id":m.winner_id} for m in matches]}


@router.get("")
async def list_tournaments(db: DB):
    rows=(await db.scalars(select(Tournament).order_by(Tournament.starts_at.desc()).limit(50))).all()
    return [await render(db,t) for t in rows]


@router.get("/{id}")
async def detail(id: str,db: DB):
    return await render(db,await find(db,id))


@router.post("",status_code=201)
async def create(body: Create,db: DB,user: Writer):
    start=int(body.starts_at.timestamp())
    if start<=now():raise HTTPException(422,"Выберите будущее время")
    t=Tournament(name=body.name.strip(),platform=body.platform,description=body.description,
                 starts_at=start,capacity=body.capacity,best_of=body.best_of,organizer_id=user.id)
    if len(t.name)<3:raise HTTPException(422,"Название слишком короткое")
    db.add(t)
    await db.commit()
    return await render(db,t)


@router.post("/{id}/entries",status_code=201)
async def enter(id: str,body: Enter,db: DB,user: Writer):
    t=await find(db,id,True)
    team=await captain(db,body.team_id,user)
    if await db.get(Entry,(t.id,team.id)):
        return await render(db,t)
    if t.status!="registration" or t.starts_at<=now():
        raise HTTPException(409,"Регистрация закрыта")
    if team.platform!=t.platform:
        raise HTTPException(422,"Команда на другом сервере")
    count=await db.scalar(select(func.count()).select_from(Entry).where(Entry.tournament_id==t.id))
    if count>=t.capacity:raise HTTPException(409,"Свободных мест нет")
    db.add(Entry(tournament_id=t.id,team_id=team.id))
    await db.commit()
    return await render(db,t)


@router.post("/{id}/start")
async def start(id: str,db: DB,user: Writer):
    t=await organizer(db,id,user)
    if t.status!="registration":raise HTTPException(409,"Турнир уже запущен")
    teams=(await db.scalars(select(Entry.team_id).where(Entry.tournament_id==t.id).
                            order_by(Entry.created_at,Entry.team_id))).all()
    if len(teams)!=t.capacity:raise HTTPException(409,"Необходимо набрать все команды")
    rounds=int(math.log2(t.capacity))
    for r in range(1,rounds+1):
        for slot in range(t.capacity//(2**r)):
            db.add(TournamentMatch(tournament_id=t.id,round_number=r,slot=slot,
               team_a_id=teams[2*slot] if r==1 else None,
               team_b_id=teams[2*slot+1] if r==1 else None))
    t.status="active"
    await db.commit()
    return await render(db,t)


@router.post("/{id}/matches/{match_id}/score")
async def score(id: str,match_id: str,body: Score,db: DB,user: Writer):
    t=await organizer(db,id,user)
    m=await db.scalar(select(TournamentMatch).where(TournamentMatch.id==match_id,
                                                   TournamentMatch.tournament_id==t.id).with_for_update())
    if not m:raise HTTPException(404,"Матч не найден")
    if m.winner_id:
        if (m.score_a,m.score_b)==(body.score_a,body.score_b):return await render(db,t)
        raise HTTPException(409,"Счёт уже зафиксирован")
    if t.status!="active" or not m.team_a_id or not m.team_b_id:
        raise HTTPException(409,"Матч ещё не готов")
    if not valid_score(t.best_of,body.score_a,body.score_b):
        raise HTTPException(422,f"Некорректный счёт BO{t.best_of}")
    m.score_a,m.score_b=body.score_a,body.score_b
    m.winner_id=m.team_a_id if body.score_a>body.score_b else m.team_b_id
    if m.round_number==int(math.log2(t.capacity)):
        t.status="completed"
    else:
        next_match=await db.scalar(select(TournamentMatch).where(
            TournamentMatch.tournament_id==t.id,
            TournamentMatch.round_number==m.round_number+1,
            TournamentMatch.slot==m.slot//2).with_for_update())
        if m.slot%2:next_match.team_b_id=m.winner_id
        else:next_match.team_a_id=m.winner_id
    await db.commit()
    return await render(db,t)
