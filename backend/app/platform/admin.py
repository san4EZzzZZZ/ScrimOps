"""Explicitly granted local operator role, not self-registration."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from .auth import DB, Reader, Writer
from .models import Scrim, ScrimResolution
from .scrims import render, valid_score, send_alert

router=APIRouter(prefix="/api/v1/admin",tags=["Администрирование"])


class Decision(BaseModel):
    score_a:int=Field(ge=0,le=3)
    score_b:int=Field(ge=0,le=3)
    reason:str=Field(min_length=8,max_length=1000)

    @field_validator("reason")
    @classmethod
    def clean(cls,v):
        v=v.strip()
        if len(v)<8:raise ValueError("Укажите обоснование решения")
        return v


def check_admin(user):
    if not user.is_admin:raise HTTPException(403,"Доступно только оператору платформы")


@router.get("/disputes")
async def disputes(db:DB,user:Reader,closed:bool=False):
    check_admin(user)
    stmt=select(Scrim).join(ScrimResolution,ScrimResolution.scrim_id==Scrim.id) if closed else select(Scrim).where(Scrim.status=="disputed")
    rows=(await db.scalars(stmt.order_by(Scrim.starts_at.desc()).limit(100))).all()
    return [await render(db,s) for s in rows]


@router.post("/disputes/{id}/resolve")
async def resolve(id:str,body:Decision,db:DB,user:Writer):
    check_admin(user)
    s=await db.scalar(select(Scrim).where(Scrim.id==id).with_for_update())
    if not s:raise HTTPException(404,"Спор не найден")
    existing=await db.get(ScrimResolution,id)
    if existing:
        if (existing.score_a,existing.score_b,existing.reason)==(body.score_a,body.score_b,body.reason):return await render(db,s)
        raise HTTPException(409,"Спор уже разрешён")
    if s.status!="disputed":raise HTTPException(409,"Матч не находится в споре")
    if not valid_score(s.best_of,body.score_a,body.score_b):raise HTTPException(422,f"Некорректный счёт BO{s.best_of}")
    s.score_a,s.score_b,s.status=body.score_a,body.score_b,"completed"
    s.version+=1
    db.add(ScrimResolution(scrim_id=id,resolver_id=user.id,score_a=body.score_a,score_b=body.score_b,reason=body.reason))
    for team_id in (s.team_a_id,s.team_b_id):await send_alert(db,team_id,"Спор по скриму разрешён оператором")
    await db.commit()
    return await render(db,s)
