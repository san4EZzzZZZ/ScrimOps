"""Captain-to-captain scheduling with version checks and two-party score reports."""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, or_, and_
from .auth import DB, Reader, Writer
from .models import Scrim, Proposal, Report, Team, Membership, User, ScrimShift, ScrimResolution, now
from .teams import get_team, captain, require_role, team_role, alert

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
    alert(db, t.captain_id, message, "#scrims")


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
