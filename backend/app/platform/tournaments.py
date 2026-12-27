"""Local single-elimination tournaments with organizer-approved scores."""
from __future__ import annotations
import os
from datetime import datetime
from typing import Literal
import math
import random
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, func, or_, and_
from .auth import DB, Reader, Writer
from .models import Tournament, TournamentMatch, TournamentReport, TournamentMaterial, Entry, Team, User, Membership, now
from app import demo
from .teams import Platform, captain, alert
from .scrims import valid_score, EvidenceInput

router=APIRouter(prefix="/api/v1/tournaments",tags=["Турниры"])


class Create(BaseModel):
    name: str=Field(min_length=3,max_length=64)
    platform: Platform
    description: str=Field(default="",max_length=500)
    starts_at: datetime
    capacity: Literal[2,4,8,16]
    best_of: Literal[1,3,5]
    rules:str=Field(default="",max_length=4000)
    registration_deadline:datetime|None=None
    publish:bool=True

    @field_validator("starts_at","registration_deadline")
    @classmethod
    def timezone_required(cls,v):
        if v is not None and (v.tzinfo is None or v.utcoffset() is None):raise ValueError("Укажите часовой пояс")
        return v


class Registration(BaseModel):
    closed:bool

class Seed(BaseModel):
    team_ids:list[str]|None=Field(default=None,max_length=16)

class RoundSchedule(BaseModel):
    starts_at:datetime
    @field_validator("starts_at")
    @classmethod
    def aware(cls,v):
        if v.tzinfo is None or v.utcoffset() is None:raise ValueError("Укажите часовой пояс")
        return v

class Enter(BaseModel):
    team_id: str


class Decision(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=300)


class Score(BaseModel):
    score_a: int=Field(ge=0,le=3)
    score_b: int=Field(ge=0,le=3)
    reason: str=Field(default="",max_length=1000)


class CaptainReport(BaseModel):
    team_id: str
    wins_for: int=Field(ge=0,le=3)
    wins_against: int=Field(ge=0,le=3)
    note: str=Field(default="",max_length=1000)


def report_state(m: TournamentMatch,reports: list[TournamentReport]):
    if m.winner_id:return "completed"
    if not reports:return "waiting"
    if len(reports)==1:return "reported"
    if (reports[0].wins_a,reports[0].wins_b)==(reports[1].wins_a,reports[1].wins_b):return "matched"
    return "disputed"


async def get_reports(db: DB,match_id: str):
    return list((await db.scalars(select(TournamentReport).where(TournamentReport.match_id==match_id))).all())


async def find(db: DB,id: str,lock: bool=False):
    stmt=select(Tournament).where(Tournament.id==id)
    if lock:stmt=stmt.with_for_update()
    t=await db.scalar(stmt)
    if not t or (not demo.enabled() and t.demo_mode and os.getenv("SCRIMOPS_ACCESS","private")=="public"):raise HTTPException(404,"Турнир не найден")
    return t


def guard_live_event(user):
    if not demo.enabled() and (os.getenv("SCRIMOPS_ACCESS","private")=="public" or os.getenv("RIOT_KEY_KIND")=="personal"):
        if os.getenv("RIOT_TOURNAMENTS_AUTHORIZED")!="1" or not user.is_admin:
            raise HTTPException(403,"Реальные турниры создаёт только оператор после проверки региональных правил и разрешений Riot; для диплома доступна демонстрация.")


async def organizer(db: DB,id: str,user: User):
    guard_live_event(user)
    t=await find(db,id,True)
    if t.organizer_id!=user.id:raise HTTPException(403,"Действие доступно организатору")
    return t


async def roster(db: DB, team_id: str) -> list[dict]:
    rows=(await db.execute(select(Membership,User).join(User,User.id==Membership.user_id).
          where(Membership.team_id==team_id).order_by(Membership.position))).all()
    return [{"user_id":u.id,"handle":u.display_name,"position":m.position} for m,u in rows]


def check_roster(t: Tournament, members: list[dict]):
    if not t.demo_mode and ({m["position"] for m in members}!={"TOP","JUNGLE","MIDDLE","BOTTOM","UTILITY"} or len(members)!=5):
        raise HTTPException(409,"Для турнира нужен полный состав из пяти игроков")


async def check_overlap(db: DB,t: Tournament,team_id: str,members: list[dict]):
    if t.demo_mode:
        return
    player_ids={m["user_id"] for m in members}
    other_ids=(await db.scalars(select(Entry.team_id).where(Entry.tournament_id==t.id,
              Entry.team_id!=team_id,Entry.status=="admitted"))).all()
    if other_ids and await db.scalar(select(Membership.user_id).where(Membership.team_id.in_(other_ids),
                   Membership.user_id.in_(player_ids)).limit(1)):
        raise HTTPException(409,"Игрок уже выступает в другой допущенной команде")


async def render(db: DB,t: Tournament):
    entries=(await db.execute(select(Entry,Team).join(Team,Team.id==Entry.team_id).
              where(Entry.tournament_id==t.id).order_by(Entry.created_at,Entry.team_id))).all()
    names={team.id:team.name for _,team in entries}
    matches=(await db.scalars(select(TournamentMatch).where(TournamentMatch.tournament_id==t.id).
              order_by(TournamentMatch.round_number,TournamentMatch.slot))).all()
    reports_by_match={}
    if matches:
        for report in (await db.scalars(select(TournamentReport).where(TournamentReport.match_id.in_([m.id for m in matches])))).all():
            reports_by_match.setdefault(report.match_id,[]).append(report)
    def side(id):return {"id":id,"name":names[id]} if id else None
    return {"id":t.id,"name":t.name,"platform":t.platform,"description":t.description,
            "organizer_id":t.organizer_id,"status":t.status,"starts_at":t.starts_at,
            "capacity":t.capacity,"best_of":t.best_of,"demo_mode":t.demo_mode,"rules":t.rules,"registration_deadline":t.registration_deadline,
            "registration_closed":t.status!="registration" or now()>=(t.registration_deadline or t.starts_at),"seed_order":t.seed_order or [],
            "admitted_count":sum(e.status=="admitted" for e,_ in entries),
            "entries":[{"id":team.id,"name":team.name,"status":e.status,
                         "roster_count": len(e.roster_snapshot) if t.status!="registration" and e.roster_snapshot else len(await roster(db,team.id))}
                         for e,team in entries],
            "matches":[{"id":m.id,"round":m.round_number,"slot":m.slot,"team_a":side(m.team_a_id),
                        "team_b":side(m.team_b_id),"score_a":m.score_a,"score_b":m.score_b,
                        "winner_id":m.winner_id,"scheduled_at":m.scheduled_at,"report_state":report_state(m,reports_by_match.get(m.id,[])),
                        "reported_team_ids":[r.team_id for r in reports_by_match.get(m.id,[])]} for m in matches]}


@router.get("")
async def list_tournaments(db:DB,platform:Platform|None=None,status:Literal["registration","closed","active","completed"]|None=None,capacity:int|None=Query(None,ge=2,le=16),limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=5000)):
    stmt=select(Tournament).where(Tournament.status!="draft")
    if not demo.enabled() and os.getenv("SCRIMOPS_ACCESS","private")=="public":stmt=stmt.where(Tournament.demo_mode.is_(False))
    if platform:stmt=stmt.where(Tournament.platform==platform)
    if status=="registration":stmt=stmt.where(Tournament.status=="registration",func.coalesce(Tournament.registration_deadline,Tournament.starts_at)>now())
    elif status=="closed":stmt=stmt.where(or_(Tournament.status=="closed",and_(Tournament.status=="registration",func.coalesce(Tournament.registration_deadline,Tournament.starts_at)<=now())))
    elif status:stmt=stmt.where(Tournament.status==status)
    if capacity:stmt=stmt.where(Tournament.capacity==capacity)
    rows=(await db.scalars(stmt.order_by(Tournament.starts_at.desc(),Tournament.id).offset(offset).limit(limit))).all()
    return [await render(db,t) for t in rows]

@router.get("/mine")
async def own_events(db:DB,user:Reader):
    participating=select(Entry.tournament_id).join(Membership,Membership.team_id==Entry.team_id).where(Membership.user_id==user.id)
    rows=(await db.scalars(select(Tournament).where(or_(Tournament.organizer_id==user.id,and_(Tournament.status!="draft",Tournament.id.in_(participating)))).order_by(Tournament.starts_at.desc()).limit(100))).all()
    return [await render(db,t) for t in rows]

@router.get("/{id}")
async def detail(id:str,db:DB):
    t=await find(db,id)
    if t.status=="draft":raise HTTPException(404,"Турнир не найден")
    return await render(db,t)


def validated_event(body:Create,demonstration:bool):
    start=int(body.starts_at.timestamp());deadline=int(body.registration_deadline.timestamp()) if body.registration_deadline else None
    if start<=now():raise HTTPException(422,"Выберите будущее время")
    if deadline and (deadline<=now() or deadline>start):raise HTTPException(422,"Регистрация должна закончиться перед стартом")
    if not demonstration and body.capacity<4:raise HTTPException(422,"Для обычного турнира требуется не менее четырёх команд (20 игроков)")
    if len(body.name.strip())<3:raise HTTPException(422,"Название слишком короткое")
    return {"name":body.name.strip(),"platform":body.platform,"description":body.description,"starts_at":start,"capacity":body.capacity,"best_of":body.best_of,"rules":body.rules,"registration_deadline":deadline}

@router.post("",status_code=201)
async def create(body:Create,db:DB,user:Writer):
    guard_live_event(user)
    demonstration=demo.enabled();values=validated_event(body,demonstration)
    t=Tournament(**values,organizer_id=user.id,demo_mode=demonstration,status="registration" if body.publish else "draft")
    db.add(t);await db.commit();return await render(db,t)

@router.patch("/{id}/draft")
async def edit_draft(id:str,body:Create,db:DB,user:Writer):
    t=await organizer(db,id,user)
    if t.status!="draft":raise HTTPException(409,"Опубликованный регламент нельзя менять как черновик")
    for k,v in validated_event(body,t.demo_mode).items():setattr(t,k,v)
    await db.commit();return await render(db,t)

@router.post("/{id}/publish")
async def publish(id:str,db:DB,user:Writer):
    t=await organizer(db,id,user)
    if t.status!="draft":raise HTTPException(409,"Турнир уже опубликован")
    if t.starts_at<=now() or (t.registration_deadline and t.registration_deadline<=now()):raise HTTPException(422,"Обновите даты черновика")
    if not t.demo_mode and t.capacity<4:raise HTTPException(422,"Нужно минимум 20 участников")
    t.status="registration";await db.commit();return await render(db,t)

@router.patch("/{id}/registration")
async def registration_state(id:str,body:Registration,db:DB,user:Writer):
    t=await organizer(db,id,user)
    if t.status not in ("registration","closed"):raise HTTPException(409,"Регистрация недоступна")
    if not body.closed and now()>=(t.registration_deadline or t.starts_at):raise HTTPException(409,"Срок регистрации истёк")
    t.status="closed" if body.closed else "registration";await db.commit();return await render(db,t)

@router.post("/{id}/seed")
async def seed(id:str,body:Seed,db:DB,user:Writer):
    t=await organizer(db,id,user)
    if t.status not in ("registration","closed"):raise HTTPException(409,"Жеребьёвка доступна до начала игр")
    ids=list((await db.scalars(select(Entry.team_id).where(Entry.tournament_id==t.id,Entry.status=="admitted"))).all())
    if len(ids)!=t.capacity:raise HTTPException(409,"Допустите все команды перед жеребьёвкой")
    if body.team_ids is None:random.SystemRandom().shuffle(ids)
    else:
        if len(body.team_ids)!=len(ids) or set(body.team_ids)!=set(ids):raise HTTPException(422,"Укажите каждую допущенную команду один раз")
        ids=body.team_ids
    t.seed_order=ids;await db.commit();return await render(db,t)

@router.get("/{id}/entries/{team_id}/review")
async def review_entry(id:str,team_id:str,db:DB,user:Reader):
    t=await find(db,id);team=await db.get(Team,team_id)
    if not team or (t.organizer_id!=user.id and team.captain_id!=user.id):raise HTTPException(403,"Заявку рассматривает капитан или организатор")
    entry=await db.get(Entry,(id,team_id))
    if not entry:raise HTTPException(404,"Заявка не найдена")
    return {"team_id":team_id,"name":team.name,"status":entry.status,"roster":entry.roster_snapshot or [],"current_roster":await roster(db,team_id),"decision_note":entry.decision_note}

@router.post("/{id}/entries/{team_id}/refresh-roster")
async def refresh_roster(id:str,team_id:str,db:DB,user:Writer):
    t=await find(db,id,True);team=await db.scalar(select(Team).where(Team.id==team_id).with_for_update())
    if not team or (t.organizer_id!=user.id and team.captain_id!=user.id):raise HTTPException(403,"Состав обновляет капитан или организатор")
    if t.status not in ("registration","closed"):raise HTTPException(409,"Состав уже зафиксирован для сетки")
    e=await db.get(Entry,(id,team_id))
    if not e or e.status not in ("pending","admitted"):raise HTTPException(409,"Заявка неактивна")
    members=await roster(db,team.id);check_roster(t,members);await check_overlap(db,t,team.id,members)
    e.roster_snapshot=members;await db.commit();return await render(db,t)


@router.post("/{id}/entries",status_code=201)
async def enter(id: str,body: Enter,db: DB,user: Writer):
    t=await find(db,id,True)
    team=await captain(db,body.team_id,user,lock=True)
    old=await db.get(Entry,(t.id,team.id))
    if old and old.status in ("pending","admitted"):
        return await render(db,t)
    if t.status!="registration" or (t.registration_deadline or t.starts_at)<=now():
        raise HTTPException(409,"Регистрация закрыта")
    if team.platform!=t.platform:
        raise HTTPException(422,"Команда на другом сервере")
    members=await roster(db,team.id)
    check_roster(t,members)
    await check_overlap(db,t,team.id,members)
    count=await db.scalar(select(func.count()).select_from(Entry).where(Entry.tournament_id==t.id,
                Entry.status.in_(["pending","admitted"])))
    if count>=t.capacity*3:raise HTTPException(409,"Список заявок заполнен")
    if old:
        old.status="pending"
        old.created_at=now()
        old.roster_snapshot=members
        old.decision_note=""
    else:
        db.add(Entry(tournament_id=t.id,team_id=team.id,status="pending",roster_snapshot=members))
    await alert(db,t.organizer_id,f"{team.name}: заявка на {t.name}","#tournaments")
    await db.commit()
    return await render(db,t)


@router.post("/{id}/entries/{team_id}/decision")
async def decide(id: str,team_id: str,body: Decision,db: DB,user: Writer):
    t=await organizer(db,id,user)
    entry=await db.get(Entry,(t.id,team_id))
    if not entry:
        raise HTTPException(404,"Заявка не найдена")
    desired="admitted" if body.approve else "rejected"
    if entry.status==desired:return await render(db,t)
    if t.status not in ("registration","closed") or entry.status not in ("pending","admitted"):
        raise HTTPException(409,"Заявка больше не рассматривается")
    team=await db.scalar(select(Team).where(Team.id==team_id).with_for_update())
    if body.approve:
        count=await db.scalar(select(func.count()).select_from(Entry).where(Entry.tournament_id==t.id,Entry.status=="admitted"))
        if count>=t.capacity:
            raise HTTPException(409,"Все места заняты")
        members=await roster(db,team_id)
        check_roster(t,members)
        await check_overlap(db,t,team_id,members)
        entry.roster_snapshot=members
    if not body.approve and not body.note.strip():raise HTTPException(422,"Укажите причину отказа")
    entry.status=desired
    t.seed_order=[]
    entry.decision_note=body.note.strip()
    await alert(db,team.captain_id,f"Заявка на {t.name}: {'допущена' if body.approve else 'отклонена'}"+(f" — {body.note}" if body.note else ""),"#tournaments")
    await db.commit()
    return await render(db,t)


@router.post("/{id}/entries/{team_id}/withdraw")
async def withdraw(id: str,team_id: str,db: DB,user: Writer):
    t=await find(db,id,True)
    await captain(db,team_id,user)
    entry=await db.get(Entry,(t.id,team_id))
    if not entry:raise HTTPException(404,"Заявка не найдена")
    if t.status not in ("registration","closed"):
        raise HTTPException(409,"Турнир уже начался")
    if entry.status not in ("pending","admitted","withdrawn"):
        raise HTTPException(409,"Заявка больше не активна")
    entry.status="withdrawn"
    t.seed_order=[]
    await db.commit()
    return await render(db,t)


@router.post("/{id}/start")
async def start(id: str,db: DB,user: Writer):
    t=await organizer(db,id,user)
    if t.status not in ("registration","closed"):raise HTTPException(409,"Турнир уже запущен")
    if not t.demo_mode and t.capacity<4:raise HTTPException(409,"Для обычного турнира необходимо минимум 20 участников")
    entries=(await db.scalars(select(Entry).where(Entry.tournament_id==t.id,Entry.status=="admitted").
                            order_by(Entry.created_at,Entry.team_id))).all()
    if len(entries)!=t.capacity:raise HTTPException(409,"Необходимо допустить все команды")
    teams=[e.team_id for e in entries]
    if t.seed_order:
        if len(t.seed_order)!=len(teams) or set(t.seed_order)!=set(teams):raise HTTPException(409,"Жеребьёвка устарела")
        teams=list(t.seed_order)
    # Serialize against roster mutations and take the actual snapshot used for this bracket.
    await db.execute(select(Team).where(Team.id.in_(teams)).order_by(Team.id).with_for_update())
    seen=set()
    for entry in entries:
        members=await roster(db,entry.team_id)
        check_roster(t,members)
        ids={m["user_id"] for m in members}
        if not t.demo_mode and seen & ids:raise HTTPException(409,"Игрок входит в несколько допущенных команд")
        seen.update(ids)
        entry.roster_snapshot=members
    rounds=int(math.log2(t.capacity))
    for r in range(1,rounds+1):
        for slot in range(t.capacity//(2**r)):
            db.add(TournamentMatch(tournament_id=t.id,round_number=r,slot=slot,
               team_a_id=teams[2*slot] if r==1 else None,
               team_b_id=teams[2*slot+1] if r==1 else None))
    t.status="active"
    await db.commit()
    return await render(db,t)


@router.patch("/{id}/rounds/{round_number}/schedule")
async def schedule_round(id:str,round_number:int,body:RoundSchedule,db:DB,user:Writer):
    t=await organizer(db,id,user)
    if t.status!="active":raise HTTPException(409,"Сначала сформируйте сетку")
    stamp=int(body.starts_at.timestamp())
    if stamp<max(t.starts_at,now()):raise HTTPException(422,"Укажите будущее время после начала турнира")
    matches=(await db.scalars(select(TournamentMatch).where(TournamentMatch.tournament_id==t.id,TournamentMatch.round_number==round_number))).all()
    if not matches or any(m.winner_id for m in matches):raise HTTPException(409,"Раунд не найден или уже сыгран")
    prior=await db.scalar(select(func.max(TournamentMatch.scheduled_at)).where(TournamentMatch.tournament_id==t.id,TournamentMatch.round_number<round_number))
    later=await db.scalar(select(func.min(TournamentMatch.scheduled_at)).where(TournamentMatch.tournament_id==t.id,TournamentMatch.round_number>round_number))
    if (prior is not None and stamp<=prior) or (later is not None and stamp>=later):raise HTTPException(422,"Нарушена последовательность раундов")
    for m in matches:m.scheduled_at=stamp
    await db.commit();return await render(db,t)


async def find_match(db: DB,t: Tournament,match_id: str,lock: bool=False):
    stmt=select(TournamentMatch).where(TournamentMatch.id==match_id,TournamentMatch.tournament_id==t.id)
    if lock:stmt=stmt.with_for_update()
    m=await db.scalar(stmt)
    if not m:raise HTTPException(404,"Матч не найден")
    return m


async def material_access(db,t,m,user):
    teams=(await db.scalars(select(Team).where(Team.id.in_([i for i in (m.team_a_id,m.team_b_id) if i])))).all()
    owned=[x.id for x in teams if x.captain_id==user.id]
    if not owned and t.organizer_id!=user.id:raise HTTPException(403,"Материалы доступны организатору и капитанам матча")
    return teams,owned


async def material_json(db,m):
    rows=(await db.scalars(select(TournamentMaterial).where(TournamentMaterial.match_id==m.id).order_by(TournamentMaterial.created_at,TournamentMaterial.id))).all()
    result=[]
    for r in rows:
        u=await db.get(User,r.author_id);team=await db.get(Team,r.team_id) if r.team_id else None
        result.append({"id":r.id,"author":u.display_name if u else "Организатор","team":team.name if team else None,"kind":r.kind,"note":r.note,"url":r.url,"created_at":r.created_at})
    return {"closed":bool(m.winner_id),"materials":result}


@router.get("/{id}/matches/{match_id}/materials")
async def materials(id:str,match_id:str,db:DB,user:Reader):
    t=await find(db,id);m=await find_match(db,t,match_id);await material_access(db,t,m,user)
    return await material_json(db,m)


@router.post("/{id}/matches/{match_id}/materials",status_code=201)
async def add_material(id:str,match_id:str,body:EvidenceInput,db:DB,user:Writer):
    t=await find(db,id,True);m=await find_match(db,t,match_id,True);teams,owned=await material_access(db,t,m,user)
    if t.status!="active" or m.winner_id or not m.team_a_id or not m.team_b_id or not await get_reports(db,m.id):raise HTTPException(409,"Материалы доступны после первого отчёта и до утверждения счёта")
    if not t.demo_mode and now()<(m.scheduled_at or t.starts_at):raise HTTPException(409,"Матч ещё не начался")
    if body.team_id is not None:
        if body.team_id not in owned:raise HTTPException(403,"Материал подаёт капитан участвующей команды")
        kind="evidence"
    elif t.organizer_id==user.id:kind="request"
    else:raise HTTPException(403,"Выберите участвующую команду")
    db.add(TournamentMaterial(match_id=m.id,author_id=user.id,team_id=body.team_id,kind=kind,note=body.note,url=body.url))
    recipients={x.captain_id for x in teams}|{t.organizer_id};recipients.discard(user.id)
    for uid in recipients:await alert(db,uid,f"{t.name}: {'запрошены материалы встречи' if kind=='request' else 'добавлен материал встречи'}","#tournaments")
    await db.commit();return await material_json(db,m)


@router.get("/{id}/matches/{match_id}/reports")
async def reports(id: str,match_id: str,db: DB,user: Reader):
    t=await find(db,id)
    m=await find_match(db,t,match_id)
    owners=(await db.scalars(select(Team.captain_id).where(Team.id.in_(
        [i for i in (m.team_a_id,m.team_b_id) if i])))).all()
    if user.id!=t.organizer_id and user.id not in owners:
        raise HTTPException(403,"Отчёты доступны организатору и капитанам матча")
    rows=await get_reports(db,m.id)
    # Keep internal comments restricted to organizer and submitting captain.
    own_teams=(await db.scalars(select(Team.id).where(Team.captain_id==user.id))).all()
    return {"state":report_state(m,rows),"reports":[{"team_id":r.team_id,"wins_a":r.wins_a,"wins_b":r.wins_b,
        "note":r.note if user.id==t.organizer_id or r.team_id in own_teams else ""} for r in rows],
        "decision_note":m.decision_note if user.id==t.organizer_id else ""}


@router.post("/{id}/matches/{match_id}/reports")
async def captain_report(id: str,match_id: str,body: CaptainReport,db: DB,user: Writer):
    t=await find(db,id,True)
    m=await find_match(db,t,match_id,True)
    if not t.demo_mode and now()<(m.scheduled_at or t.starts_at):raise HTTPException(409,"Матч ещё не начался")
    if body.team_id not in (m.team_a_id,m.team_b_id):
        raise HTTPException(403,"Команда не участвует в этом матче")
    await captain(db,body.team_id,user)
    a,b=(body.wins_for,body.wins_against) if body.team_id==m.team_a_id else (body.wins_against,body.wins_for)
    if not valid_score(t.best_of,a,b):raise HTTPException(422,f"Некорректный счёт BO{t.best_of}")
    previous=await db.get(TournamentReport,(m.id,body.team_id))
    if previous:
        if (previous.wins_a,previous.wins_b,previous.note)==(a,b,body.note):
            return await render(db,t)
        raise HTTPException(409,"Отчёт уже отправлен")
    if t.status!="active" or m.winner_id or not m.team_a_id or not m.team_b_id:
        raise HTTPException(409,"Матч не принимает отчёты")
    db.add(TournamentReport(match_id=m.id,team_id=body.team_id,wins_a=a,wins_b=b,note=body.note))
    await alert(db,t.organizer_id,f"{t.name}: получен отчёт капитана","#tournaments")
    await db.commit()
    return await render(db,t)


@router.post("/{id}/matches/{match_id}/score")
async def score(id: str,match_id: str,body: Score,db: DB,user: Writer):
    t=await organizer(db,id,user)
    m=await find_match(db,t,match_id,True)
    if m.winner_id:
        if (m.score_a,m.score_b)==(body.score_a,body.score_b):return await render(db,t)
        raise HTTPException(409,"Счёт уже зафиксирован")
    if t.status!="active" or not m.team_a_id or not m.team_b_id:
        raise HTTPException(409,"Матч ещё не готов")
    if not t.demo_mode and now()<(m.scheduled_at or t.starts_at):raise HTTPException(409,"Матч ещё не начался")
    if not valid_score(t.best_of,body.score_a,body.score_b):
        raise HTTPException(422,f"Некорректный счёт BO{t.best_of}")
    rows=await get_reports(db,m.id)
    agreed=len(rows)==2 and all((r.wins_a,r.wins_b)==(body.score_a,body.score_b) for r in rows)
    if not agreed and (rows or not t.demo_mode) and not body.reason.strip():
        raise HTTPException(409,"Нужна причина ручного решения: отчёты отсутствуют или не совпадают со счётом")
    m.score_a,m.score_b=body.score_a,body.score_b
    m.winner_id=m.team_a_id if body.score_a>body.score_b else m.team_b_id
    m.decision_note=body.reason.strip()
    m.decided_by=user.id
    m.decided_at=now()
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
