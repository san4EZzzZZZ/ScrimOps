"""Player listings, five-position rosters, and invitations."""
from __future__ import annotations
from typing import Literal
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, func, or_, update
from sqlalchemy.exc import IntegrityError
from app import demo
from .auth import DB, Reader, Writer, user_public
from .models import User, Listing, Team, Membership, Invitation, Notification, UserPreference, now

router = APIRouter(prefix="/api/v1", tags=["Игроки и команды"])
Position = Literal["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
Platform = Literal["ru","euw","eune","tr","na","br","lan","las","kr","jp","oce","sg","ph","tw","th","vn"]
POSITIONS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")


class ListingInput(BaseModel):
    platform: Platform
    position: Position
    rank: str = Field(default="", max_length=32)
    availability: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=500)
    riot_id: str = Field(default="", max_length=64)
    published: bool = True

    @field_validator("riot_id")
    @classmethod
    def validate_riot(cls, v):
        v = v.strip()
        if v and (v.count("#") != 1 or not all(x.strip() for x in v.split("#"))):
            raise ValueError("Введите Riot ID в формате Имя#тег")
        return v


class TeamSettings(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    description: str = Field(default="", max_length=500)
    rank_requirement: str = Field(default="", max_length=32)
    availability: str = Field(default="", max_length=120)
    recruiting: bool = True

    @field_validator("name")
    @classmethod
    def clean_name(cls, v):
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Имя команды слишком короткое")
        return v


class TeamInput(TeamSettings):
    platform: Platform
    position: Position


class InviteInput(BaseModel):
    user_id: str = Field(min_length=36, max_length=36)
    position: Position


class AnswerInput(BaseModel):
    accept: bool


async def alert(db: DB, user_id: str, text: str, target: str) -> None:
    category=next((k for k,v in NOTICE_CATEGORIES.items() if target in v),None)
    preference=await db.get(UserPreference,user_id)
    if category and preference and not getattr(preference,category):return
    db.add(Notification(user_id=user_id, text=text[:240], target=target))


def listing_json(item: Listing, owner: User) -> dict:
    return {**user_public(owner), "platform": item.platform, "position": item.position,
            "rank": item.rank, "rank_verified": False, "riot_id": item.riot_id,
            "riot_verified": False, "availability": item.availability,
            "description": item.description, "published": item.published}


async def team_json(db: DB, team: Team) -> dict:
    rows = (await db.execute(select(Membership, User).join(User, User.id == Membership.user_id)
                            .where(Membership.team_id == team.id))).all()
    roster = [{"user": user_public(u), "position": m.position, "role": m.role} for m, u in rows]
    roster.sort(key=lambda r: POSITIONS.index(r["position"]))
    taken = {r["position"] for r in roster}
    return {"id": team.id, "name": team.name, "platform": team.platform,
            "description": team.description, "captain_id": team.captain_id,
            "rank_requirement":team.rank_requirement,"availability":team.availability,"recruiting":team.recruiting,
            "roster": roster, "open_positions": [p for p in POSITIONS if p not in taken]}


async def get_team(db: DB, id: str, lock: bool = False) -> Team:
    stmt = select(Team).where(Team.id == id)
    if lock:
        stmt = stmt.with_for_update()
    team = await db.scalar(stmt)
    if team is None:
        raise HTTPException(404, "Команда не найдена")
    return team


async def captain(db: DB, team_id: str, user: User, lock: bool = False) -> Team:
    team = await get_team(db, team_id, lock)
    if team.captain_id != user.id:
        raise HTTPException(403, "Действие доступно капитану команды")
    return team


async def team_role(db: DB, team: Team, user: User) -> str | None:
    if team.captain_id == user.id:
        return "captain"
    m=await db.get(Membership,(team.id,user.id))
    return m.role if m else None


async def require_role(db:DB,team_id:str,user:User,roles:set[str],lock:bool=False)->Team:
    team=await get_team(db,team_id,lock)
    if await team_role(db,team,user) not in roles:
        raise HTTPException(403,"Недостаточно полномочий в выбранной команде")
    return team


def recruiter_teams(user: User):
    return select(Membership.team_id).where(Membership.user_id==user.id,Membership.role.in_(["captain","manager"]))


@router.get("/listings/me")
async def my_listing(db: DB, user: Reader):
    item = await db.get(Listing, user.id)
    return listing_json(item, user) if item else None


@router.put("/listings/me")
async def update_listing(body: ListingInput, db: DB, user: Writer):
    if body.riot_id:
        from app.riot_erasure import fingerprints
        from .models import RiotErasureKey
        n,t=body.riot_id.split("#",1)
        if await db.scalar(select(RiotErasureKey.digest).where(RiotErasureKey.digest.in_(fingerprints(name=n,tag=t))).limit(1)):
            raise HTTPException(422,"Этот Riot ID недоступен для публикации")
    item = await db.get(Listing, user.id)
    if item is None:
        item = Listing(user_id=user.id, **body.model_dump())
        db.add(item)
    else:
        for k, v in body.model_dump().items():
            setattr(item, k, v)
    await db.commit()
    return listing_json(item, user)


@router.get("/listings")
async def listings(db: DB, platform: Platform | None = None, position: Position | None = None,
                   limit: int = Query(50, ge=1, le=100), offset:int=Query(0,ge=0,le=5000),
                   search:str=Query("",max_length=80),rank:str=Query("",max_length=32),availability:str=Query("",max_length=120)):
    stmt = select(Listing, User).join(User, User.id == Listing.user_id).where(Listing.published.is_(True))
    if platform:
        stmt = stmt.where(Listing.platform == platform)
    if position:
        stmt = stmt.where(Listing.position == position)
    if search.strip():
        q=search.strip().casefold();stmt=stmt.where(or_(func.lower(User.display_name).contains(q,autoescape=True),func.lower(Listing.riot_id).contains(q,autoescape=True)) if demo.enabled() else func.lower(User.display_name).contains(q,autoescape=True))
    if rank.strip():stmt=stmt.where(func.lower(Listing.rank).contains(rank.strip().casefold(),autoescape=True))
    if availability.strip():stmt=stmt.where(func.lower(Listing.availability).contains(availability.strip().casefold(),autoescape=True))
    rows = (await db.execute(stmt.order_by(Listing.updated_at.desc(),User.id).offset(offset).limit(limit))).all()
    return [listing_json(item, owner) if demo.enabled() else {**listing_json(item,owner),"riot_id":""} for item, owner in rows]


@router.get("/teams")
async def teams(db: DB, platform: Platform | None = None, position: Position | None = None,
                limit: int = Query(50, ge=1, le=100),offset:int=Query(0,ge=0,le=5000),
                search:str=Query("",max_length=80),rank:str=Query("",max_length=32),availability:str=Query("",max_length=120),recruiting:bool|None=None):
    stmt = select(Team)
    if platform:
        stmt = stmt.where(Team.platform == platform)
    if position:stmt=stmt.where(~select(Membership.user_id).where(Membership.team_id==Team.id,Membership.position==position).exists())
    if search.strip():stmt=stmt.where(func.lower(Team.name).contains(search.strip().casefold(),autoescape=True))
    if rank.strip():stmt=stmt.where(func.lower(Team.rank_requirement).contains(rank.strip().casefold(),autoescape=True))
    if availability.strip():stmt=stmt.where(func.lower(Team.availability).contains(availability.strip().casefold(),autoescape=True))
    if recruiting is not None:
        stmt=stmt.where(Team.recruiting.is_(recruiting))
        if recruiting:stmt=stmt.where(select(func.count()).select_from(Membership).where(Membership.team_id==Team.id).scalar_subquery()<5)
    rows = (await db.scalars(stmt.order_by(Team.created_at.desc(),Team.id).offset(offset).limit(limit))).all()
    return [await team_json(db,item) for item in rows]


@router.get("/teams/me")
async def my_teams(db: DB, user: Reader):
    rows = (await db.scalars(select(Team).join(Membership, Membership.team_id == Team.id)
                            .where(Membership.user_id == user.id))).all()
    return [await team_json(db, t) for t in rows]


@router.post("/teams", status_code=201)
async def create_team(body: TeamInput, db: DB, user: Writer):
    team = Team(name=body.name, slug=body.name.casefold(), platform=body.platform,
                description=body.description,rank_requirement=body.rank_requirement,availability=body.availability,recruiting=body.recruiting,captain_id=user.id)
    db.add(team)
    try:
        await db.flush()
        db.add(Membership(team_id=team.id, user_id=user.id, position=body.position, role="captain"))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Команда с таким названием уже существует") from None
    return await team_json(db, team)


@router.patch("/teams/{team_id}")
async def update_team(team_id:str,body:TeamSettings,db:DB,user:Writer):
    team=await captain(db,team_id,user,lock=True)
    team.slug=body.name.casefold()
    for key,value in body.model_dump().items():setattr(team,key,value)
    try:await db.commit()
    except IntegrityError:
        await db.rollback();raise HTTPException(409,"Команда с таким названием уже существует") from None
    return await team_json(db,team)


@router.get("/teams/{team_id}")
async def team_detail(team_id: str, db: DB):
    return await team_json(db, await get_team(db, team_id))


async def invite_json(db: DB, item: Invitation) -> dict:
    team = await db.get(Team, item.team_id)
    target = await db.get(User, item.user_id)
    status = "expired" if item.status == "pending" and item.expires_at <= now() else item.status
    return {"id": item.id, "team_id": item.team_id, "team_name": team.name, "user": user_public(target),
            "position": item.position, "status": status, "expires_at": item.expires_at}


@router.post("/teams/{team_id}/invitations", status_code=201)
async def invite(team_id: str, body: InviteInput, db: DB, user: Writer):
    team = await require_role(db,team_id,user,{"captain","manager"},lock=True)
    if await db.get(User, body.user_id) is None:
        raise HTTPException(404, "Игрок не найден")
    if await db.get(Membership, (team.id, body.user_id)):
        raise HTTPException(409, "Игрок уже в составе")
    if await db.scalar(select(Membership).where(Membership.team_id == team.id, Membership.position == body.position)):
        raise HTTPException(409, "Позиция занята")
    previous = await db.scalar(select(Invitation).where(Invitation.team_id == team.id,
                 Invitation.user_id == body.user_id, Invitation.position == body.position,
                 Invitation.status == "pending", Invitation.expires_at > now()))
    if previous:
        return await invite_json(db, previous)
    item = Invitation(team_id=team.id, user_id=body.user_id, position=body.position, expires_at=now() + 7*86400)
    db.add(item)
    await alert(db, body.user_id, f"{team.name} приглашает в состав", "#invitations")
    await db.commit()
    return await invite_json(db, item)


@router.get("/invitations")
async def invitations(db: DB, user: Reader):
    stmt = select(Invitation).join(Team, Team.id == Invitation.team_id).where(
        (Invitation.user_id == user.id) | (Invitation.team_id.in_(recruiter_teams(user))))
    rows = (await db.scalars(stmt.order_by(Invitation.created_at.desc()).limit(100))).all()
    return [await invite_json(db, item) for item in rows]


@router.post("/invitations/{invite_id}/answer")
async def answer(invite_id: str, body: AnswerInput, db: DB, user: Writer):
    item = await db.scalar(select(Invitation).where(Invitation.id == invite_id).with_for_update())
    if item is None or item.user_id != user.id:
        raise HTTPException(404, "Приглашение не найдено")
    desired = "accepted" if body.accept else "declined"
    if item.status == desired:
        return await invite_json(db, item)
    if item.status != "pending" or item.expires_at <= now():
        raise HTTPException(409, "Приглашение больше не действует")
    team = await get_team(db, item.team_id, lock=True)
    if body.accept:
        if await db.get(Membership, (team.id, user.id)) or await db.scalar(select(Membership).where(
            Membership.team_id == team.id, Membership.position == item.position)):
            raise HTTPException(409, "Позиция уже занята или игрок состоит в команде")
        db.add(Membership(team_id=team.id, user_id=user.id, position=item.position, role="member"))
    item.status = desired
    await alert(db, team.captain_id, f"{user.display_name}: {'принял' if body.accept else 'отклонил'} приглашение", "#invitations")
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Позиция уже занята") from None
    return await invite_json(db, item)


@router.post("/invitations/{invite_id}/withdraw")
async def withdraw_invitation(invite_id:str,db:DB,user:Writer):
    item=await db.scalar(select(Invitation).where(Invitation.id==invite_id).with_for_update())
    if item is None:raise HTTPException(404,"Приглашение не найдено")
    team=await require_role(db,item.team_id,user,{"captain","manager"},lock=True)
    if item.status=="withdrawn":return await invite_json(db,item)
    if item.status!="pending" or item.expires_at<=now():raise HTTPException(409,"Приглашение больше не действует")
    item.status="withdrawn"
    await alert(db,item.user_id,f"{team.name}: приглашение отозвано","#invitations")
    await db.commit()
    return await invite_json(db,item)


NOTICE_CATEGORIES={"team":("#invitations","#applications","#my-teams"),"scrim":("#scrims","#scrim-search","#practice-queue","#calendar"),"tournament":("#tournaments",),"training":("#training","#team-training","#duels","#challenges","#achievements")}

@router.get("/notifications")
async def notifications(db:DB,user:Reader,read:bool|None=None,category:Literal["team","scrim","tournament","training"]|None=None,limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0,le=5000)):
    stmt=select(Notification).where(Notification.user_id==user.id)
    if read is not None:stmt=stmt.where(Notification.read.is_(read))
    if category:stmt=stmt.where(Notification.target.in_(NOTICE_CATEGORIES[category]))
    rows=(await db.scalars(stmt.order_by(Notification.created_at.desc(),Notification.id).offset(offset).limit(limit))).all()
    return [{"id":n.id,"text":n.text,"target":n.target,"read":n.read,"created_at":n.created_at,"category":next((k for k,v in NOTICE_CATEGORIES.items() if n.target in v),"general")} for n in rows]

@router.get("/notifications/unread-count")
async def unread_count(db:DB,user:Reader):
    return {"count":await db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id==user.id,Notification.read.is_(False)))}

@router.post("/notifications/read-all")
async def read_all_notices(db:DB,user:Writer):
    result=await db.execute(update(Notification).where(Notification.user_id==user.id,Notification.read.is_(False)).values(read=True))
    await db.commit()
    return {"ok":True,"changed":result.rowcount}


@router.post("/notifications/{notification_id}/read")
async def read_notice(notification_id: str, db: DB, user: Writer):
    n = await db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise HTTPException(404, "Уведомление не найдено")
    n.read = True
    await db.commit()
    return {"ok": True}


class ApplicationInput(BaseModel):
    position: Position
    note: str = Field(default="", max_length=500)


from .models import Application


async def application_json(db: DB, item: Application) -> dict:
    team = await db.get(Team, item.team_id)
    applicant = await db.get(User, item.user_id)
    status = "expired" if item.status == "pending" and item.expires_at <= now() else item.status
    return {"id":item.id,"team_id":team.id,"team_name":team.name,"user":user_public(applicant),
            "position":item.position,"note":item.note,"status":status,"expires_at":item.expires_at}


@router.post("/teams/{team_id}/applications", status_code=201)
async def apply_to_team(team_id: str, body: ApplicationInput, db: DB, user: Writer):
    team = await get_team(db, team_id, lock=True)
    if not team.recruiting:raise HTTPException(409,"Команда закрыла приём заявок")
    if await db.get(Membership,(team.id,user.id)):
        raise HTTPException(409,"Вы уже в составе")
    if await db.scalar(select(Membership).where(Membership.team_id==team.id,Membership.position==body.position)):
        raise HTTPException(409,"Позиция занята")
    previous=await db.scalar(select(Application).where(Application.team_id==team.id,
        Application.user_id==user.id,Application.position==body.position,
        Application.status=="pending",Application.expires_at>now()))
    if previous:
        return await application_json(db,previous)
    item=Application(team_id=team.id,user_id=user.id,position=body.position,note=body.note,expires_at=now()+7*86400)
    db.add(item)
    await alert(db,team.captain_id,f"{user.display_name} подал заявку в {team.name}","#applications")
    await db.commit()
    return await application_json(db,item)


@router.get("/applications")
async def applications(db: DB,user: Reader):
    stmt=select(Application).join(Team,Team.id==Application.team_id).where(
        (Application.user_id==user.id)|(Application.team_id.in_(recruiter_teams(user))))
    rows=(await db.scalars(stmt.order_by(Application.created_at.desc()).limit(100))).all()
    return [await application_json(db,item) for item in rows]


@router.post("/applications/{application_id}/withdraw")
async def withdraw_application(application_id:str,db:DB,user:Writer):
    item=await db.scalar(select(Application).where(Application.id==application_id).with_for_update())
    if item is None or item.user_id!=user.id:raise HTTPException(404,"Заявка не найдена")
    if item.status=="withdrawn":return await application_json(db,item)
    if item.status!="pending" or item.expires_at<=now():raise HTTPException(409,"Заявка больше не действует")
    team=await get_team(db,item.team_id)
    item.status="withdrawn"
    await alert(db,team.captain_id,f"{user.display_name}: заявка отозвана","#applications")
    await db.commit()
    return await application_json(db,item)


@router.post("/applications/{application_id}/answer")
async def answer_application(application_id: str, body: AnswerInput, db: DB,user: Writer):
    item=await db.scalar(select(Application).where(Application.id==application_id).with_for_update())
    if not item:
        raise HTTPException(404,"Заявка не найдена")
    team=await require_role(db,item.team_id,user,{"captain","manager"},lock=True)
    desired="accepted" if body.accept else "declined"
    if item.status==desired:
        return await application_json(db,item)
    if item.status!="pending" or item.expires_at<=now():
        raise HTTPException(409,"Заявка больше не действует")
    if body.accept:
        if await db.get(Membership,(team.id,item.user_id)) or await db.scalar(select(Membership).where(
            Membership.team_id==team.id,Membership.position==item.position)):
            raise HTTPException(409,"Позиция уже занята или игрок в составе")
        db.add(Membership(team_id=team.id,user_id=item.user_id,position=item.position,role="member"))
    item.status=desired
    await alert(db,item.user_id,f"Заявка в {team.name}: {'принята' if body.accept else 'отклонена'}","#applications")
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409,"Позиция уже занята") from None
    return await application_json(db,item)


@router.delete("/teams/{team_id}/members/{member_id}")
async def remove_member(team_id: str,member_id: str,db: DB,user: Writer):
    team=await captain(db,team_id,user,lock=True)
    if member_id==team.captain_id:
        raise HTTPException(409,"Капитана нельзя исключить из собственной команды")
    member=await db.get(Membership,(team.id,member_id))
    if member is None:raise HTTPException(404,"Участник не найден")
    await db.delete(member)
    await alert(db,member_id,f"Вы больше не в составе {team.name}","#my-teams")
    await db.commit()
    return await team_json(db,team)


@router.post("/teams/{team_id}/leave")
async def leave_team(team_id: str,db: DB,user: Writer):
    team=await get_team(db,team_id,lock=True)
    if team.captain_id==user.id:
        raise HTTPException(409,"Капитан не может покинуть команду без передачи прав")
    member=await db.get(Membership,(team.id,user.id))
    if not member:raise HTTPException(404,"Вы не состоите в этой команде")
    await db.delete(member)
    await alert(db,team.captain_id,f"{user.display_name} покинул состав {team.name}","#my-teams")
    await db.commit()
    return {"ok":True}


class RoleInput(BaseModel):
    role: Literal["member","manager","coach"]


@router.patch("/teams/{team_id}/members/{member_id}/role")
async def assign_role(team_id:str,member_id:str,body:RoleInput,db:DB,user:Writer):
    team=await captain(db,team_id,user,lock=True)
    if member_id==team.captain_id:raise HTTPException(409,"Нельзя изменить права капитана")
    member=await db.get(Membership,(team.id,member_id))
    if member is None:raise HTTPException(404,"Участник не найден")
    member.role=body.role
    role_names={"member":"игрок","manager":"менеджер","coach":"тренер"}
    await alert(db,member_id,f"{team.name}: назначена роль {role_names[body.role]}","#my-teams")
    await db.commit()
    return await team_json(db,team)
