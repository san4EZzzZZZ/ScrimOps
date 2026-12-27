"""Observational training challenges and friendly comparisons; no prizes or ranking."""
from typing import Literal
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import select,or_,and_,func,text
from app import demo
from app.lol import ensure_history,ensure_profile_cache
from .auth import DB,Reader,Writer
from .models import GameLink,PersonalChallenge,FriendlyDuel,User,now
from .teams import alert
router=APIRouter(prefix='/api/v1/challenges',tags=['Испытания'])
TEMPLATES={
 'farm':{'id':'farm','title':'Контроль фарма','metric':'cs','unit':'крипов','target':180,'description':'Наблюдаемый фарм за один рейтинговый соло-матч.'},
 'damage':{'id':'damage','title':'Урон чемпионам','metric':'damage','unit':'урона','target':20000,'description':'Наблюдаемый урон по чемпионам за одну игру.'},
 'vision':{'id':'vision','title':'Контроль видимости','metric':'vision','unit':'очков обзора','target':20,'description':'Наблюдаемый показатель обзора за одну игру.'}}
Template=Literal['farm','damage','vision']
class Start(BaseModel):
    template_id:Template
    link_id:str
    duration_days:Literal[1,3,7]=3
class DuelStart(Start):
    opponent_handle:str=Field(min_length=3,max_length=32)
class DuelAnswer(BaseModel):
    accept:bool
    link_id:str|None=None

def profile(link:GameLink):return {'game_name':link.game_name,'tag_line':link.tag_line,'platform':link.platform,'source':link.source,'verified':False}
async def owned_link(db,user_id,id):
    if not id:raise HTTPException(422,'Выберите сохранённый игровой профиль')
    link=await db.get(GameLink,id)
    if not link or link.user_id!=user_id:raise HTTPException(404,'Игровой профиль не найден')
    return link

async def observations(db,ref,demonstration):
    if not ref:return []
    if demonstration:
        try:return demo.matches(demo.player(ref['game_name'],ref['tag_line'],ref['platform']))
        except HTTPException:return []
    if db.get_bind().dialect.name!='postgresql':return []
    await ensure_history(db);await ensure_profile_cache(db)
    args={'n':ref['game_name'].casefold(),'t':ref['tag_line'].casefold(),'p':ref['platform']}
    rows=(await db.execute(text("""SELECT matches FROM player_match_history WHERE game_name=:n AND tag_line=:t AND platform=:p
        UNION ALL SELECT data->'matches' FROM player_profile_cache WHERE game_name=:n AND tag_line=:t AND platform=:p"""),args)).all()
    return [m for row in rows if isinstance(row[0],list) for m in row[0] if isinstance(m,dict)]

def best(records,metric,starts,ends,demonstration=False):
    # Demo fixtures deliberately predate live challenge creation; real observations must be inside the actual window.
    low=demo.FIXTURE_TIME-7*86400*1000 if demonstration else starts*1000
    high=max(ends*1000,demo.FIXTURE_TIME) if demonstration else min(ends,now())*1000
    found={}
    for m in records:
        ts=m.get('started_at');value=m.get(metric);duration=m.get('duration_seconds')
        if m.get('queue_id')!=420 or not isinstance(ts,int) or not low<=ts<=high or not isinstance(duration,int) or duration<300 or not isinstance(value,int) or isinstance(value,bool) or value<0 or not isinstance(m.get('id'),str):continue
        item=(value,ts,m['id']);found.setdefault(m['id'],item)
    return max(found.values()) if found else None

def challenge_json(c):
    status='expired' if c.status=='active' and c.ends_at<=now() else c.status
    return {'id':c.id,'template':TEMPLATES[c.template_id],'profile':c.profile,'link_available':c.link_id is not None,'starts_at':c.starts_at,'ends_at':c.ends_at,'status':status,'demo':c.demo_mode,'best_value':c.best_value,'best_match_id':c.best_match_id}

@router.get('/templates')
async def templates():return list(TEMPLATES.values())

@router.get('')
async def challenges(db:DB,user:Reader):
    entries=(await db.scalars(select(PersonalChallenge).where(PersonalChallenge.user_id==user.id).order_by(PersonalChallenge.starts_at.desc()).limit(100))).all()
    return [challenge_json(c) for c in entries]

@router.post('',status_code=201)
async def start(body:Start,db:DB,user:Writer):
    link=await owned_link(db,user.id,body.link_id);created=now()
    active=await db.scalar(select(func.count()).select_from(PersonalChallenge).where(PersonalChallenge.user_id==user.id,PersonalChallenge.status=='active',PersonalChallenge.ends_at>created))
    if active>=20:raise HTTPException(409,'Сначала завершите часть активных испытаний')
    c=PersonalChallenge(user_id=user.id,link_id=link.id,profile=profile(link),template_id=body.template_id,starts_at=created,ends_at=created+body.duration_days*86400,demo_mode=demo.enabled())
    db.add(c);await db.commit();return challenge_json(c)

@router.post('/{id}/check')
async def check(id:str,db:DB,user:Writer):
    c=await db.scalar(select(PersonalChallenge).where(PersonalChallenge.id==id,PersonalChallenge.user_id==user.id).with_for_update())
    if not c:raise HTTPException(404,'Испытание не найдено')
    if c.status=='completed':return challenge_json(c)
    if not c.link_id or not await db.get(GameLink,c.link_id):raise HTTPException(409,'Сохранённый профиль удалён; начните новое испытание')
    records=await observations(db,c.profile,c.demo_mode)
    result=best(records,TEMPLATES[c.template_id]['metric'],c.starts_at,c.ends_at,c.demo_mode)
    if result and (c.best_value is None or result[0]>c.best_value):c.best_value,c.best_match_id=result[0],result[2]
    if c.best_value is not None and c.best_value>=TEMPLATES[c.template_id]['target']:c.status='completed'
    elif now()>=c.ends_at:c.status='expired'
    await db.commit();return challenge_json(c)

async def duel_json(db,d):
    a,b=await db.get(User,d.inviter_id),await db.get(User,d.invitee_id)
    status='expired' if d.status=='pending' and d.invite_expires_at<=now() else d.status
    return {'id':d.id,'inviter':{'id':a.id,'handle':a.display_name},'invitee':{'id':b.id,'handle':b.display_name},'profile_a':d.profile_a,'profile_b':d.profile_b,'template':TEMPLATES[d.template_id],
      'duration_days':d.duration_days,'invite_expires_at':d.invite_expires_at,'starts_at':d.starts_at,'ends_at':d.ends_at,'status':status,'demo':d.demo_mode,'a_best':d.a_best,'b_best':d.b_best,'a_match_id':d.a_match_id,'b_match_id':d.b_match_id,'winner_id':d.winner_id}

async def find_duel(db,id,user):
    d=await db.scalar(select(FriendlyDuel).where(FriendlyDuel.id==id,or_(FriendlyDuel.inviter_id==user.id,FriendlyDuel.invitee_id==user.id)).with_for_update())
    if not d:raise HTTPException(404,'Дуэль не найдена')
    return d

@router.get('/duels/list')
async def duels(db:DB,user:Reader):
    rows=(await db.scalars(select(FriendlyDuel).where(or_(FriendlyDuel.inviter_id==user.id,FriendlyDuel.invitee_id==user.id)).order_by(FriendlyDuel.created_at.desc()).limit(100))).all()
    return [await duel_json(db,d) for d in rows]

@router.post('/duels/create',status_code=201)
async def create_duel(body:DuelStart,db:DB,user:Writer):
    link=await owned_link(db,user.id,body.link_id);other=await db.scalar(select(User).where(User.handle==body.opponent_handle.strip().casefold()))
    if not other or other.id==user.id:raise HTTPException(422,'Выберите другого зарегистрированного игрока')
    pending=await db.scalar(select(func.count()).select_from(FriendlyDuel).where(or_(FriendlyDuel.inviter_id==user.id,FriendlyDuel.invitee_id==user.id),or_(and_(FriendlyDuel.status=='pending',FriendlyDuel.invite_expires_at>now()),and_(FriendlyDuel.status=='active',FriendlyDuel.ends_at>now()))))
    if pending>=10:raise HTTPException(409,'Слишком много активных вызовов')
    duplicate=await db.scalar(select(FriendlyDuel.id).where(or_(and_(FriendlyDuel.inviter_id==user.id,FriendlyDuel.invitee_id==other.id),and_(FriendlyDuel.inviter_id==other.id,FriendlyDuel.invitee_id==user.id)),or_(and_(FriendlyDuel.status=='pending',FriendlyDuel.invite_expires_at>now()),and_(FriendlyDuel.status=='active',FriendlyDuel.ends_at>now()))).limit(1))
    if duplicate:raise HTTPException(409,'У вас уже есть активный вызов')
    d=FriendlyDuel(inviter_id=user.id,invitee_id=other.id,link_a_id=link.id,profile_a=profile(link),template_id=body.template_id,duration_days=body.duration_days,invite_expires_at=now()+7*86400,demo_mode=demo.enabled())
    db.add(d);await alert(db,other.id,'Получен дружеский вызов: сравнение публичных игровых показателей','#duels');await db.commit();return await duel_json(db,d)

@router.post('/duels/{id}/answer')
async def answer_duel(id:str,body:DuelAnswer,db:DB,user:Writer):
    d=await find_duel(db,id,user)
    if d.invitee_id!=user.id:raise HTTPException(403,'Ответить на вызов может получатель')
    if d.status!='pending' or d.invite_expires_at<=now():raise HTTPException(409,'Вызов больше не действует')
    if body.accept:
        link=await owned_link(db,user.id,body.link_id)
        if not d.link_a_id or not await db.get(GameLink,d.link_a_id):raise HTTPException(409,'Профиль автора вызова удалён')
        if link.platform!=d.profile_a['platform']:raise HTTPException(422,'Выберите профиль на том же сервере')
        if (link.name_key,link.tag_key)==(d.profile_a['game_name'].casefold(),d.profile_a['tag_line'].casefold()):raise HTTPException(422,'Выберите другой игровой профиль')
        d.link_b_id=link.id;d.profile_b=profile(link);d.starts_at=now();d.ends_at=d.starts_at+d.duration_days*86400;d.status='active'
    else:d.status='declined'
    await alert(db,d.inviter_id,'Дружеский вызов '+('принят' if body.accept else 'отклонён'),'#duels');await db.commit();return await duel_json(db,d)

@router.post('/duels/{id}/cancel')
async def cancel_duel(id:str,db:DB,user:Writer):
    d=await find_duel(db,id,user)
    if d.inviter_id!=user.id or d.status!='pending':raise HTTPException(409,'Отозвать можно только исходящий ожидающий вызов')
    d.status='cancelled';await alert(db,d.invitee_id,'Дружеский вызов отозван','#duels');await db.commit();return await duel_json(db,d)

@router.post('/duels/{id}/check')
async def check_duel(id:str,db:DB,user:Writer):
    d=await find_duel(db,id,user)
    if d.status!='active' or not d.starts_at or not d.ends_at:return await duel_json(db,d)
    if not d.link_a_id or not d.link_b_id or not await db.get(GameLink,d.link_a_id) or not await db.get(GameLink,d.link_b_id):raise HTTPException(409,'Один из сохранённых профилей удалён')
    metric=TEMPLATES[d.template_id]['metric']
    for prefix,ref in [('a',d.profile_a),('b',d.profile_b)]:
        value=best(await observations(db,ref,d.demo_mode),metric,d.starts_at,d.ends_at,d.demo_mode)
        current=getattr(d,prefix+'_best')
        if value and (current is None or value[0]>current):setattr(d,prefix+'_best',value[0]);setattr(d,prefix+'_match_id',value[2])
    if d.demo_mode or now()>=d.ends_at:
        if d.a_best is not None and d.b_best is not None:
            if d.a_best==d.b_best:d.status='draw'
            else:d.status='completed';d.winner_id=d.inviter_id if d.a_best>d.b_best else d.invitee_id
        elif now()>=d.ends_at:d.status='expired'
    await db.commit();return await duel_json(db,d)
