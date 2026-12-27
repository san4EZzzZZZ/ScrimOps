"""Account-local preferences and support queue. No external email or payments."""
from typing import Literal
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,Field,field_validator
from sqlalchemy import select,func
from .auth import DB,Reader,Writer
from .models import UserPreference,SupportTicket,User,now
from .teams import alert
router=APIRouter(prefix='/api/v1',tags=['Настройки и помощь'])
class Preferences(BaseModel):
    team:bool=True
    scrim:bool=True
    tournament:bool=True
    training:bool=True
@router.get('/settings/notifications')
async def get_preferences(db:DB,user:Reader):
    row=await db.get(UserPreference,user.id)
    return {k:getattr(row,k) if row else True for k in ('team','scrim','tournament','training')}
@router.put('/settings/notifications')
async def save_preferences(body:Preferences,db:DB,user:Writer):
    await db.scalar(select(User).where(User.id==user.id).with_for_update())
    row=await db.get(UserPreference,user.id)
    if not row:db.add(UserPreference(user_id=user.id,**body.model_dump()))
    else:
        for k,v in body.model_dump().items():setattr(row,k,v)
    await db.commit();return body.model_dump()

class TicketInput(BaseModel):
    category:Literal['account','data','bug','other']
    subject:str=Field(min_length=3,max_length=100)
    body:str=Field(min_length=5,max_length=4000)
    @field_validator('subject','body')
    @classmethod
    def clean(cls,v):
        if not v.strip():raise ValueError('Поле не должно быть пустым')
        return v.strip()
class Resolve(BaseModel):
    response:str=Field(min_length=3,max_length=2000)
    @field_validator('response')
    @classmethod
    def clean(cls,v):
        if len(v.strip())<3:raise ValueError('Укажите ответ')
        return v.strip()

def ticket(t):return {'id':t.id,'category':t.category,'subject':t.subject,'body':t.body,'status':t.status,'response':t.response,'created_at':t.created_at,'resolved_at':t.resolved_at}
@router.get('/support/tickets')
async def tickets(db:DB,user:Reader):
    rows=(await db.scalars(select(SupportTicket).where(SupportTicket.user_id==user.id).order_by(SupportTicket.created_at.desc()).limit(100))).all()
    return [ticket(t) for t in rows]
@router.post('/support/tickets',status_code=201)
async def create_ticket(body:TicketInput,db:DB,user:Writer):
    await db.scalar(select(User).where(User.id==user.id).with_for_update());recent=await db.scalar(select(func.count()).select_from(SupportTicket).where(SupportTicket.user_id==user.id,SupportTicket.created_at>now()-86400))
    if recent>=10:raise HTTPException(429,'Слишком много обращений за сутки')
    t=SupportTicket(user_id=user.id,**body.model_dump());db.add(t);await db.commit();return ticket(t)
@router.get('/admin/support')
async def admin_tickets(db:DB,user:Reader):
    if not user.is_admin:raise HTTPException(403,'Доступно оператору')
    rows=(await db.scalars(select(SupportTicket).order_by(SupportTicket.created_at.desc()).limit(100))).all();return [ticket(t) for t in rows]
@router.post('/admin/support/{id}/resolve')
async def resolve_ticket(id:str,body:Resolve,db:DB,user:Writer):
    if not user.is_admin:raise HTTPException(403,'Доступно оператору')
    t=await db.scalar(select(SupportTicket).where(SupportTicket.id==id).with_for_update())
    if not t:raise HTTPException(404,'Обращение не найдено')
    if t.status=='resolved':raise HTTPException(409,'Обращение уже закрыто')
    t.status='resolved';t.response=body.response;t.resolved_at=now();await alert(db,t.user_id,'Получен ответ на обращение в поддержку','#support');await db.commit();return ticket(t)
