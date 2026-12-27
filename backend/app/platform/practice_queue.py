"""Voluntary practice opponent discovery by region, format and time only.

No alternative skill rating, MMR, Elo, ladder or rank reward. Both captains/managers
must confirm before actually scheduling a scrim.
"""
from typing import Literal
from uuid import uuid4
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import select,func,or_,text
from app import demo
from .auth import DB,Reader,Writer
from .models import PracticeQueueEntry,Team,Membership,Scrim,Proposal,User,now
from .teams import get_team,team_role,require_role,alert
from .scrims import Schedule,validated_time,check_booking
router=APIRouter(prefix='/api/v1/practice-queue',tags=['Тренировочная очередь'])
ACTIVE=('searching','found')
SEARCH_TTL=600
READY_TTL=120

class Join(Schedule):
    best_of:Literal[1,3,5]
class Ready(BaseModel):
    pair_id:str=Field(min_length=36,max_length=36)
class Cancel(BaseModel):
    run_id:str=Field(min_length=36,max_length=36)

async def lock_region(db,platform):
    # All mutations on a region use the same transaction lock; concurrent joins cannot miss each other.
    if db.get_bind().dialect.name=='postgresql':
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),{'key':'scrimops:practice:'+platform})

async def roster_size(db,team_id):
    return await db.scalar(select(func.count()).select_from(Membership).where(Membership.team_id==team_id))

async def shared_recruiter(db,a,b):
    first=select(Membership.user_id).where(Membership.team_id==a,Membership.role.in_(['captain','manager']))
    second=select(Membership.user_id).where(Membership.team_id==b,Membership.role.in_(['captain','manager']))
    return await db.scalar(first.intersect(second).limit(1)) is not None

async def booked(db,team_id,start,duration):
    end=start+duration*60
    return await db.scalar(select(Scrim.id).where(Scrim.status.in_(['confirmed','reported']),or_(Scrim.team_a_id==team_id,Scrim.team_b_id==team_id),Scrim.starts_at<end,Scrim.starts_at+Scrim.duration_minutes*60>start).limit(1)) is not None

async def expire_region(db,platform):
    rows=(await db.scalars(select(PracticeQueueEntry).join(Team,Team.id==PracticeQueueEntry.team_id).where(Team.platform==platform,PracticeQueueEntry.status.in_(ACTIVE),PracticeQueueEntry.expires_at<=now()))).all()
    for entry in rows:entry.status='expired';entry.ready=False

async def present(db,team,user,entry):
    role=await team_role(db,team,user)
    size=await roster_size(db,team.id)
    common={'team_id':team.id,'team_name':team.name,'platform':team.platform,'roster_count':size,'eligible':demo.enabled() or size==5,'demo':demo.enabled(),'can_manage':role in ('captain','manager'),'server_time':now()}
    if not entry:return {**common,'status':'idle'}
    peer=await db.get(PracticeQueueEntry,entry.peer_team_id) if entry.peer_team_id else None
    matching=peer is not None and peer.pair_id==entry.pair_id and entry.pair_id is not None
    other=await db.get(Team,entry.peer_team_id) if entry.peer_team_id else None
    state='expired' if entry.status in ACTIVE and entry.expires_at<=now() else entry.status
    return {**common,'run_id':entry.run_id,'pair_id':entry.pair_id,'status':state,'preferred_start':entry.preferred_start,
            'starts_at':entry.matched_start or entry.preferred_start,'duration_minutes':entry.duration_minutes,'best_of':entry.best_of,'expires_at':entry.expires_at,
            'peer_name':other.name if other else None,'ready':entry.ready,'peer_ready':bool(matching and peer.ready),'scrim_id':entry.scrim_id}

@router.get('/{team_id}')
async def queue_state(team_id:str,db:DB,user:Reader):
    team=await get_team(db,team_id)
    if not await team_role(db,team,user):raise HTTPException(404,'Команда не найдена или недоступна')
    return await present(db,team,user,await db.get(PracticeQueueEntry,team.id))

@router.post('/{team_id}/join')
async def join(team_id:str,body:Join,db:DB,user:Writer):
    team=await require_role(db,team_id,user,{'captain','manager'});await lock_region(db,team.platform);await expire_region(db,team.platform)
    if not demo.enabled() and await roster_size(db,team.id)!=5:raise HTTPException(409,'Для очереди нужен полный состав из пяти игроков')
    start=validated_time(body)
    if start<now()+300 or start>now()+90*86400:raise HTTPException(422,'Выбери время от пяти минут до 90 дней вперёд')
    if await booked(db,team.id,start,body.duration_minutes):raise HTTPException(409,'У твоей команды уже есть встреча в этот интервал')
    entry=await db.get(PracticeQueueEntry,team.id)
    if entry and entry.status in ACTIVE:raise HTTPException(409,'Команда уже в очереди')
    fields=dict(run_id=str(uuid4()),created_by=user.id,preferred_start=start,duration_minutes=body.duration_minutes,best_of=body.best_of,status='searching',expires_at=now()+SEARCH_TTL,pair_id=None,peer_team_id=None,matched_start=None,ready=False,scrim_id=None,updated_at=now())
    if not entry:entry=PracticeQueueEntry(team_id=team.id,**fields);db.add(entry)
    else:
        for k,v in fields.items():setattr(entry,k,v)
    await db.flush()
    candidates=(await db.scalars(select(PracticeQueueEntry).join(Team,Team.id==PracticeQueueEntry.team_id).where(Team.platform==team.platform,Team.captain_id!=team.captain_id,PracticeQueueEntry.team_id!=team.id,PracticeQueueEntry.status=='searching',PracticeQueueEntry.expires_at>now(),PracticeQueueEntry.preferred_start>=max(now()+300,start-1800),PracticeQueueEntry.preferred_start<=start+1800,PracticeQueueEntry.best_of==entry.best_of,PracticeQueueEntry.duration_minutes==entry.duration_minutes).order_by(PracticeQueueEntry.updated_at).limit(100))).all()
    for peer in candidates:
        if await shared_recruiter(db,team.id,peer.team_id):continue
        if not demo.enabled() and await roster_size(db,peer.team_id)!=5:continue
        meeting=max(start,peer.preferred_start)
        if await booked(db,team.id,meeting,entry.duration_minutes) or await booked(db,peer.team_id,meeting,entry.duration_minutes):continue
        pair=str(uuid4());deadline=now()+READY_TTL
        for x,y in ((entry,peer),(peer,entry)):
            x.status='found';x.pair_id=pair;x.peer_team_id=y.team_id;x.matched_start=meeting;x.ready=False;x.expires_at=deadline
        other=await db.get(Team,peer.team_id)
        await alert(db,team.captain_id,'Найден соперник для тренировочной встречи','#practice-queue')
        await alert(db,other.captain_id,'Найден соперник для тренировочной встречи','#practice-queue')
        break
    await db.commit();return await present(db,team,user,entry)

@router.post('/{team_id}/ready')
async def ready(team_id:str,body:Ready,db:DB,user:Writer):
    team=await require_role(db,team_id,user,{'captain','manager'});await lock_region(db,team.platform);await expire_region(db,team.platform)
    entry=await db.get(PracticeQueueEntry,team.id)
    if not entry or entry.pair_id!=body.pair_id:raise HTTPException(409,'Состояние очереди изменилось')
    if entry.status=='confirmed':return await present(db,team,user,entry)
    if entry.status!='found' or not entry.peer_team_id or entry.expires_at<=now():raise HTTPException(409,'Время подтверждения истекло')
    peer=await db.get(PracticeQueueEntry,entry.peer_team_id)
    if not peer or peer.pair_id!=entry.pair_id or peer.status!='found':raise HTTPException(409,'Соперник больше не в очереди')
    if await shared_recruiter(db,team.id,peer.team_id):raise HTTPException(403,'Нельзя управлять согласием обеих сторон')
    if not demo.enabled() and (await roster_size(db,team.id)!=5 or await roster_size(db,peer.team_id)!=5):raise HTTPException(409,'Одна из команд больше не имеет полного состава')
    entry.ready=True
    if peer.ready:
        if not entry.matched_start or entry.matched_start<=now():raise HTTPException(409,'Выбранное время уже прошло')
        a,b=sorted([entry.team_id,peer.team_id]);s=Scrim(team_a_id=a,team_b_id=b,best_of=entry.best_of,starts_at=entry.matched_start,duration_minutes=entry.duration_minutes,proposed_by=a,status='confirmed')
        db.add(s);await db.flush();await check_booking(db,s)
        db.add(Proposal(scrim_id=s.id,version=1,team_id=a,starts_at=s.starts_at,duration_minutes=s.duration_minutes))
        for x in (entry,peer):x.status='confirmed';x.scrim_id=s.id
        other=await db.get(Team,peer.team_id);await alert(db,team.captain_id,'Тренировочная встреча подтверждена обоими составами','#scrims');await alert(db,other.captain_id,'Тренировочная встреча подтверждена обоими составами','#scrims')
    await db.commit();return await present(db,team,user,entry)

@router.post('/{team_id}/cancel')
async def cancel(team_id:str,body:Cancel,db:DB,user:Writer):
    team=await require_role(db,team_id,user,{'captain','manager'});await lock_region(db,team.platform);await expire_region(db,team.platform)
    entry=await db.get(PracticeQueueEntry,team.id)
    if not entry or entry.run_id!=body.run_id:raise HTTPException(409,'Состояние очереди изменилось')
    if entry.status not in ACTIVE:raise HTTPException(409,'Поиск уже завершён; согласованную встречу можно отменить в скримах')
    peer=await db.get(PracticeQueueEntry,entry.peer_team_id) if entry.peer_team_id else None
    if peer and peer.pair_id==entry.pair_id and peer.status=='found':
        peer.status='searching' if peer.preferred_start>now()+300 else 'expired';peer.pair_id=None;peer.peer_team_id=None;peer.matched_start=None;peer.ready=False;peer.expires_at=now()+SEARCH_TTL
        other=await db.get(Team,peer.team_id);await alert(db,other.captain_id,'Соперник отменил поиск тренировочной встречи','#practice-queue')
    entry.status='cancelled';entry.ready=False;entry.pair_id=None;entry.peer_team_id=None;entry.matched_start=None
    await db.commit();return await present(db,team,user,entry)
