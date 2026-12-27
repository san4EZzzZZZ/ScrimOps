"""Captain-to-captain scheduling with version checks and two-party score reports."""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from urllib.parse import urlparse
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, or_, and_
from .auth import DB, Reader, Writer
from .models import Scrim, Proposal, Report, Team, Membership, User, ScrimShift, ScrimResolution, ScrimSlot, ScrimDisputeMessage, now
from .teams import get_team, captain, require_role, team_role, alert, Platform

router = APIRouter(prefix="/api/v1/scrims", tags=["Скримы"])


class Schedule(BaseModel):
    starts_at: datetime
    duration_minutes: int = Field(ge=30, le=480)

    @field_validator("starts_at")
    @classmethod
    def timezone_required(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Укажите часовой пояс")
        return value


class CreateScrim(Schedule):
    team_id: str
    opponent_id: str
    best_of: Literal[1, 3, 5]


class Reply(BaseModel):
    team_id: str
    expected_version: int = Field(ge=1)
    action: Literal["accept","decline","cancel"]


class Counter(Schedule):
    team_id: str
    expected_version: int = Field(ge=1)


class SubmitScore(BaseModel):
    team_id: str
    expected_version: int = Field(ge=1)
    wins_for: int = Field(ge=0, le=3)
    wins_against: int = Field(ge=0, le=3)
    note: str = Field(default="", max_length=1000)


def validated_time(schedule: Schedule) -> int:
    start = int(schedule.starts_at.timestamp())
    if start <= now():
        raise HTTPException(422, "Выберите будущее время")
    return start


def valid_score(best_of: int, a: int, b: int) -> bool:
    required = best_of // 2 + 1
    return max(a,b) == required and 0 <= min(a,b) < required


def opponent(scrim: Scrim, team_id: str) -> str:
    if team_id == scrim.team_a_id:
        return scrim.team_b_id
    if team_id == scrim.team_b_id:
        return scrim.team_a_id
    raise HTTPException(403, "Команда не участвует в скриме")


async def locked_scrim(db: DB, id: str, team_id: str, user: User, schedule:bool=True) -> Scrim:
    item = await db.scalar(select(Scrim).where(Scrim.id == id).with_for_update())
    if not item:
        raise HTTPException(404, "Скрим не найден")
    other=opponent(item,team_id)
    if schedule:
        await require_role(db,team_id,user,{"captain","manager"})
        counterparty=await get_team(db,other)
        if await team_role(db,counterparty,user) in ("captain","manager"):
            raise HTTPException(403,"Нельзя согласовывать встречу от обеих сторон")
    else:
        await captain(db,team_id,user)
    return item


def version_check(item: Scrim, expected: int):
    if item.version != expected:
        raise HTTPException(409, "Скрим изменился. Обновите страницу.")


async def check_booking(db: DB, item: Scrim, proposed_start: int | None = None, proposed_duration: int | None = None):
    # Acquire the same pair of team-row locks in deterministic order. Every confirmation
    # goes through here, so two overlapping bookings for a team cannot both commit in PostgreSQL.
    ids = sorted([item.team_a_id, item.team_b_id])
    await db.execute(select(Team).where(Team.id.in_(ids)).order_by(Team.id).with_for_update())
    start = item.starts_at if proposed_start is None else proposed_start
    duration = item.duration_minutes if proposed_duration is None else proposed_duration
    end = start + duration * 60
    conflict = await db.scalar(select(Scrim.id).where(
        Scrim.id != item.id,
        Scrim.status.in_(["confirmed","reported"]),
        or_(Scrim.team_a_id.in_(ids), Scrim.team_b_id.in_(ids)),
        Scrim.starts_at < end,
        Scrim.starts_at + Scrim.duration_minutes * 60 > start
    ).limit(1))
    if conflict:
        raise HTTPException(409, "У одной из команд уже есть встреча в этот интервал")


async def send_alert(db: DB, team_id: str, message: str):
    t = await db.get(Team, team_id)
    await alert(db, t.captain_id, message, "#scrims")


async def render(db: DB, s: Scrim) -> dict:
    a, b = await db.get(Team, s.team_a_id), await db.get(Team, s.team_b_id)
    reports = (await db.scalars(select(Report).where(Report.scrim_id == s.id))).all()
    proposals = (await db.scalars(select(Proposal).where(Proposal.scrim_id == s.id).order_by(Proposal.version))).all()
    shift = await db.get(ScrimShift, s.id)
    resolution=await db.get(ScrimResolution,s.id)
    return {"resolution":{"score_a":resolution.score_a,"score_b":resolution.score_b,"reason":resolution.reason,"created_at":resolution.created_at} if resolution else None,
            "reschedule": {"team_id":shift.team_id,"starts_at":shift.starts_at,"duration_minutes":shift.duration_minutes} if shift else None,
            "id": s.id, "team_a": {"id": a.id,"name": a.name}, "team_b": {"id": b.id,"name": b.name},
            "status": s.status,"best_of": s.best_of,"starts_at": s.starts_at,"duration_minutes": s.duration_minutes,
            "proposed_by": s.proposed_by,"version": s.version,"score_a": s.score_a,"score_b": s.score_b,
            "reports": [{"team_id":r.team_id,"wins_a":r.wins_a,"wins_b":r.wins_b,"note":r.note} for r in reports],
            "proposals": [{"version":p.version,"team_id":p.team_id,"starts_at":p.starts_at,"duration_minutes":p.duration_minutes} for p in proposals]}


@router.get("")
async def scrims(db: DB, user: Reader):
    membership = select(Membership.team_id).where(Membership.user_id == user.id)
    rows = (await db.scalars(select(Scrim).where(or_(Scrim.team_a_id.in_(membership),
                Scrim.team_b_id.in_(membership))).order_by(Scrim.starts_at.desc()).limit(100))).all()
    return [await render(db, s) for s in rows]


@router.post("", status_code=201)
async def propose(body: CreateScrim, db: DB, user: Writer):
    a = await require_role(db,body.team_id,user,{"captain","manager"})
    b = await get_team(db,body.opponent_id)
    if await team_role(db,b,user) in ("captain","manager"):
        raise HTTPException(403,"Нельзя согласовывать встречу от обеих сторон")
    if a.id == b.id or a.captain_id == b.captain_id:
        raise HTTPException(422, "Выберите другую команду с другим капитаном")
    if a.platform != b.platform:
        raise HTTPException(422, "Команды должны быть на одном сервере")
    s = Scrim(team_a_id=a.id, team_b_id=b.id, best_of=body.best_of,
              starts_at=validated_time(body), duration_minutes=body.duration_minutes, proposed_by=a.id)
    db.add(s)
    await db.flush()
    db.add(Proposal(scrim_id=s.id, version=1, team_id=a.id, starts_at=s.starts_at,
                    duration_minutes=s.duration_minutes))
    await send_alert(db, b.id, f"{a.name} предлагает скрим")
    await db.commit()
    return await render(db,s)


class SlotInput(Schedule):
    team_id:str
    best_of:Literal[1,3,5]

class SlotOffer(BaseModel):
    team_id:str


def slot_json(slot:ScrimSlot,team:Team,blocked:bool=False):
    state="expired" if slot.status=="open" and slot.starts_at<=now() else "blocked" if slot.status=="open" and blocked else slot.status
    return {"id":slot.id,"team_id":team.id,"team_name":team.name,"platform":team.platform,"starts_at":slot.starts_at,"duration_minutes":slot.duration_minutes,"best_of":slot.best_of,"status":state,"scrim_id":slot.scrim_id}

@router.get("/slots")
async def slots(db:DB,user:Reader,mine:bool=False,platform:Platform|None=None,best_of:int|None=Query(None,ge=1,le=5),from_time:int|None=Query(None,ge=0),to_time:int|None=Query(None,ge=0),limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=5000)):
    if best_of is not None and best_of not in (1,3,5):raise HTTPException(422,"Неподдерживаемый формат")
    if from_time is not None and to_time is not None and from_time>=to_time:raise HTTPException(422,"Проверьте диапазон дат")
    conflict=select(Scrim.id).where(Scrim.status.in_(["confirmed","reported"]),or_(Scrim.team_a_id==ScrimSlot.team_id,Scrim.team_b_id==ScrimSlot.team_id),Scrim.starts_at<ScrimSlot.starts_at+ScrimSlot.duration_minutes*60,Scrim.starts_at+Scrim.duration_minutes*60>ScrimSlot.starts_at).exists()
    stmt=select(ScrimSlot,Team,conflict.label("blocked")).join(Team,Team.id==ScrimSlot.team_id)
    if mine:stmt=stmt.where(ScrimSlot.team_id.in_(select(Membership.team_id).where(Membership.user_id==user.id)))
    else:stmt=stmt.where(ScrimSlot.status=="open",ScrimSlot.starts_at>now(),~conflict)
    if platform:stmt=stmt.where(Team.platform==platform)
    if best_of:stmt=stmt.where(ScrimSlot.best_of==best_of)
    if from_time is not None:stmt=stmt.where(ScrimSlot.starts_at>=from_time)
    if to_time is not None:stmt=stmt.where(ScrimSlot.starts_at<to_time)
    rows=(await db.execute(stmt.order_by(ScrimSlot.starts_at,ScrimSlot.id).offset(offset).limit(limit))).all()
    return [slot_json(s,t,blocked) for s,t,blocked in rows]

@router.post("/slots",status_code=201)
async def publish_slot(body:SlotInput,db:DB,user:Writer):
    team=await require_role(db,body.team_id,user,{"captain","manager"},lock=True)
    start=validated_time(body);end=start+body.duration_minutes*60
    if start>now()+90*86400:raise HTTPException(422,"Можно опубликовать время не более чем на 90 дней вперёд")
    existing=await db.scalar(select(ScrimSlot.id).where(ScrimSlot.team_id==team.id,ScrimSlot.status=="open",ScrimSlot.starts_at>now(),ScrimSlot.starts_at<end,ScrimSlot.starts_at+ScrimSlot.duration_minutes*60>start).limit(1))
    booked=await db.scalar(select(Scrim.id).where(Scrim.status.in_(["confirmed","reported"]),or_(Scrim.team_a_id==team.id,Scrim.team_b_id==team.id),Scrim.starts_at<end,Scrim.starts_at+Scrim.duration_minutes*60>start).limit(1))
    if existing or booked:raise HTTPException(409,"У команды есть встреча или открытое время в этом интервале")
    slot=ScrimSlot(team_id=team.id,created_by=user.id,starts_at=start,duration_minutes=body.duration_minutes,best_of=body.best_of)
    db.add(slot);await db.commit();return slot_json(slot,team)

async def lock_slot(db:DB,slot_id:str):
    slot=await db.scalar(select(ScrimSlot).where(ScrimSlot.id==slot_id).with_for_update())
    if not slot:raise HTTPException(404,"Свободное время не найдено")
    return slot

@router.post("/slots/{slot_id}/withdraw")
async def withdraw_slot(slot_id:str,db:DB,user:Writer):
    slot=await lock_slot(db,slot_id);team=await require_role(db,slot.team_id,user,{"captain","manager"})
    if slot.status=="withdrawn":return slot_json(slot,team)
    if slot.status!="open" or slot.starts_at<=now():raise HTTPException(409,"Это время уже недоступно")
    slot.status="withdrawn";await db.commit();return slot_json(slot,team)

@router.post("/slots/{slot_id}/offer",status_code=201)
async def offer_slot(slot_id:str,body:SlotOffer,db:DB,user:Writer):
    slot=await lock_slot(db,slot_id)
    if slot.status!="open" or slot.starts_at<=now():raise HTTPException(409,"Это время уже недоступно. Обновите список.")
    a=await require_role(db,body.team_id,user,{"captain","manager"});b=await get_team(db,slot.team_id)
    if a.id==b.id or a.captain_id==b.captain_id or await team_role(db,b,user) in ("captain","manager"):
        raise HTTPException(403,"Нельзя предложить встречу собственной команде или управлять обеими сторонами")
    if a.platform!=b.platform:raise HTTPException(422,"Команды должны быть на одном сервере")
    s=Scrim(team_a_id=a.id,team_b_id=b.id,best_of=slot.best_of,starts_at=slot.starts_at,duration_minutes=slot.duration_minutes,proposed_by=a.id)
    db.add(s);await db.flush();await check_booking(db,s)
    db.add(Proposal(scrim_id=s.id,version=1,team_id=a.id,starts_at=s.starts_at,duration_minutes=s.duration_minutes))
    slot.status="consumed";slot.scrim_id=s.id
    await send_alert(db,b.id,f"{a.name} предлагает скрим на опубликованное время")
    await db.commit();return await render(db,s)


@router.post("/{scrim_id}/reply")
async def reply(scrim_id: str, body: Reply, db: DB, user: Writer):
    s = await locked_scrim(db, scrim_id, body.team_id, user)
    version_check(s, body.expected_version)
    other = opponent(s, body.team_id)
    shift = await db.get(ScrimShift,s.id)
    if s.status == "confirmed" and shift and body.action in ("accept","decline"):
        if shift.team_id == body.team_id:
            raise HTTPException(409,"Подтвердить перенос должен соперник")
        if body.action == "accept":
            if shift.starts_at <= now() or s.starts_at <= now():
                raise HTTPException(409,"Время встречи уже прошло")
            await check_booking(db,s,shift.starts_at,shift.duration_minutes)
            s.starts_at,s.duration_minutes=shift.starts_at,shift.duration_minutes
        await db.delete(shift)
        s.version+=1
        await send_alert(db,other,"Перенос подтверждён" if body.action=="accept" else "Перенос отклонён: прежнее время сохраняется")
        await db.commit()
        return await render(db,s)
    if body.action == "cancel":
        if s.status not in ("pending","confirmed"):
            raise HTTPException(409, "Встречу нельзя отменить")
        if s.status == "pending" and s.proposed_by != body.team_id:
            raise HTTPException(403, "Ответьте на предложение")
        s.status = "cancelled"
        if shift: await db.delete(shift)
    else:
        if s.status != "pending" or s.proposed_by == body.team_id:
            raise HTTPException(409, "Ответ доступен второй стороне")
        if body.action == "accept":
            if s.starts_at <= now():
                raise HTTPException(409, "Время предложения уже прошло")
            await check_booking(db,s)
            s.status = "confirmed"
        else:
            s.status = "declined"
    s.version += 1
    await send_alert(db, other, {"confirmed":"Скрим подтверждён","declined":"Предложение отклонено",
                                "cancelled":"Скрим отменён"}[s.status])
    await db.commit()
    return await render(db,s)


@router.post("/{scrim_id}/counter")
async def counter(scrim_id: str, body: Counter, db: DB, user: Writer):
    s = await locked_scrim(db, scrim_id, body.team_id, user)
    version_check(s, body.expected_version)
    if s.status == "confirmed":
        if s.starts_at <= now():
            raise HTTPException(409,"Нельзя переносить уже начавшуюся встречу")
        shift=await db.get(ScrimShift,s.id)
        if shift and shift.team_id==body.team_id:
            raise HTTPException(409,"Дождитесь ответа соперника")
        starts=validated_time(body)
        if shift:
            shift.team_id=body.team_id
            shift.starts_at=starts
            shift.duration_minutes=body.duration_minutes
        else:
            db.add(ScrimShift(scrim_id=s.id,team_id=body.team_id,starts_at=starts,duration_minutes=body.duration_minutes))
        s.version+=1
        db.add(Proposal(scrim_id=s.id,version=s.version,team_id=body.team_id,starts_at=starts,duration_minutes=body.duration_minutes))
        await send_alert(db,opponent(s,body.team_id),"Предложен перенос подтверждённой встречи")
        await db.commit()
        return await render(db,s)
    if s.status != "pending" or s.proposed_by == body.team_id:
        raise HTTPException(409, "Встреча не ожидает вашего ответа")
    s.starts_at = validated_time(body)
    s.duration_minutes = body.duration_minutes
    s.proposed_by = body.team_id
    s.version += 1
    db.add(Proposal(scrim_id=s.id, version=s.version, team_id=body.team_id, starts_at=s.starts_at,
                    duration_minutes=s.duration_minutes))
    await send_alert(db, opponent(s,body.team_id), "Получено предложение другого времени")
    await db.commit()
    return await render(db,s)


@router.post("/{scrim_id}/reports")
async def report(scrim_id: str, body: SubmitScore, db: DB, user: Writer):
    s = await locked_scrim(db,scrim_id,body.team_id,user,schedule=False)
    a,b = (body.wins_for,body.wins_against) if body.team_id==s.team_a_id else (body.wins_against,body.wins_for)
    if not valid_score(s.best_of,a,b):
        raise HTTPException(422, f"Некорректный счёт BO{s.best_of}")
    existing = await db.get(Report,(s.id,body.team_id))
    if existing:
        if (existing.wins_a,existing.wins_b,existing.note)==(a,b,body.note):
            return await render(db,s)
        raise HTTPException(409,"Отчёт уже отправлен")
    version_check(s,body.expected_version)
    if s.status not in ("confirmed","reported") or s.starts_at > now():
        raise HTTPException(409,"Счёт можно указать после начала подтверждённого скрима")
    shift = await db.get(ScrimShift,s.id)
    if shift: await db.delete(shift)
    r = Report(scrim_id=s.id,team_id=body.team_id,wins_a=a,wins_b=b,note=body.note)
    db.add(r)
    other = opponent(s,body.team_id)
    second = await db.get(Report,(s.id,other))
    if second:
        if (a,b)==(second.wins_a,second.wins_b):
            s.score_a,s.score_b,s.status=a,b,"completed"
        else:
            s.status="disputed"
    else:
        s.status="reported"
    s.version+=1
    await send_alert(db,other,{"reported":"Получен отчёт о счёте","completed":"Счёт подтверждён обеими сторонами",
                               "disputed":"Счёт не совпал — встреча оспаривается"}[s.status])
    await db.commit()
    return await render(db,s)


class EvidenceInput(BaseModel):
    note:str=Field(min_length=2,max_length=2000)
    url:str=Field(default="",max_length=500)
    team_id:str|None=None
    @field_validator("note")
    @classmethod
    def clean(cls,v):
        v=v.strip()
        if len(v)<2:raise ValueError("Добавьте описание материала")
        return v
    @field_validator("url")
    @classmethod
    def safe_url(cls,v):
        v=v.strip()
        if v:
            u=urlparse(v)
            if u.scheme not in ("http","https") or not u.hostname or u.username or u.password or any(ord(c)<32 for c in v):raise ValueError("Нужна обычная ссылка HTTP или HTTPS без учётных данных")
        return v

class OpenDispute(EvidenceInput):
    team_id:str
    expected_version:int=Field(ge=1)

async def dispute_access(db,scrim_id,user,lock=False,require_case=True):
    stmt=select(Scrim).where(Scrim.id==scrim_id)
    if lock:stmt=stmt.with_for_update()
    s=await db.scalar(stmt)
    if not s:raise HTTPException(404,"Спор не найден")
    teams=(await db.scalars(select(Team).where(Team.id.in_([s.team_a_id,s.team_b_id])))).all()
    owned=[t.id for t in teams if t.captain_id==user.id]
    if not user.is_admin and not owned:raise HTTPException(403,"Материалы доступны капитанам и оператору")
    resolved=await db.get(ScrimResolution,s.id)
    if require_case and s.status!="disputed" and not resolved:raise HTTPException(404,"Спор ещё не открыт")
    return s,owned,resolved

async def dispute_json(db,s,resolved):
    rows=(await db.scalars(select(ScrimDisputeMessage).where(ScrimDisputeMessage.scrim_id==s.id).order_by(ScrimDisputeMessage.created_at,ScrimDisputeMessage.id))).all()
    messages=[]
    for r in rows:
        author=await db.get(User,r.author_id);team=await db.get(Team,r.team_id) if r.team_id else None
        messages.append({"id":r.id,"author":author.display_name if author else "Оператор","team":team.name if team else None,"kind":r.kind,"note":r.note,"url":r.url,"created_at":r.created_at})
    return {"scrim_id":s.id,"status":"resolved" if resolved else "disputed","messages":messages,"resolution":{"score_a":resolved.score_a,"score_b":resolved.score_b,"reason":resolved.reason,"created_at":resolved.created_at} if resolved else None}

@router.get("/{id}/dispute")
async def get_dispute(id:str,db:DB,user:Reader):
    s,_,resolved=await dispute_access(db,id,user);return await dispute_json(db,s,resolved)

@router.post("/{id}/dispute/open")
async def open_dispute(id:str,body:OpenDispute,db:DB,user:Writer):
    s,owned,resolved=await dispute_access(db,id,user,lock=True,require_case=False)
    if body.team_id not in owned:raise HTTPException(403,"Спор открывает капитан участвующей команды")
    version_check(s,body.expected_version)
    if resolved or s.status not in ("confirmed","reported") or s.starts_at+s.duration_minutes*60>now():raise HTTPException(409,"Спор можно открыть после завершения времени подтверждённой встречи")
    s.status="disputed";s.version+=1
    shift=await db.get(ScrimShift,s.id)
    if shift:await db.delete(shift)
    db.add(ScrimDisputeMessage(scrim_id=s.id,author_id=user.id,team_id=body.team_id,kind="evidence",note=body.note,url=body.url))
    await send_alert(db,opponent(s,body.team_id),"Капитан открыл спор по результату встречи")
    await db.commit();return await dispute_json(db,s,None)

@router.post("/{id}/dispute/messages",status_code=201)
async def add_dispute_message(id:str,body:EvidenceInput,db:DB,user:Writer):
    s,owned,resolved=await dispute_access(db,id,user,lock=True)
    if resolved or s.status!="disputed":raise HTTPException(409,"Спор уже закрыт")
    if user.is_admin:
        kind="request";team_id=None
    else:
        if body.team_id not in owned:raise HTTPException(403,"Выберите участвующую команду")
        kind="evidence";team_id=body.team_id
    db.add(ScrimDisputeMessage(scrim_id=s.id,author_id=user.id,team_id=team_id,kind=kind,note=body.note,url=body.url))
    if kind=="request":
        for tid in (s.team_a_id,s.team_b_id):await send_alert(db,tid,"Оператор запросил дополнительные материалы по спору")
    await db.commit();return await dispute_json(db,s,None)
