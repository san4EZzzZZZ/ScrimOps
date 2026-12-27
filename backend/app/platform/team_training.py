"""Training tasks visible only to active members of a chosen team."""
from datetime import datetime
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from .auth import DB, Reader, Writer
from .models import TeamTrainingTask, Membership, User, now
from .teams import get_team, require_role, team_role, alert

router=APIRouter(prefix="/api/v1/teams/{team_id}/training",tags=["Тренерская команды"])


class Create(BaseModel):
    title: str=Field(min_length=2,max_length=100)
    note: str=Field(default="",max_length=2000)
    match_ref: str=Field(default="",max_length=100)
    assignee_id: str|None=None
    due_at: datetime|None=None

    @field_validator("title")
    @classmethod
    def clean(cls,v):
        v=v.strip()
        if len(v)<2:raise ValueError("Заголовок слишком короткий")
        return v

    @field_validator("due_at")
    @classmethod
    def aware(cls,v):
        if v and (v.tzinfo is None or v.utcoffset() is None):raise ValueError("Укажите часовой пояс")
        return v


class Update(BaseModel):
    completed: bool


async def render(db:DB,t:TeamTrainingTask):
    assignee=await db.get(User,t.assignee_id) if t.assignee_id else None
    author=await db.get(User,t.author_id)
    return {"id":t.id,"title":t.title,"note":t.note,"match_ref":t.match_ref,"assignee_id":t.assignee_id,
            "assignee":assignee.display_name if assignee else None,"author":author.display_name,
            "due_at":t.due_at,"completed":t.completed,"created_at":t.created_at}


async def visible_team(db:DB,team_id:str,user:User):
    team=await get_team(db,team_id)
    role=await team_role(db,team,user)
    if not role:raise HTTPException(404,"Команда не найдена или недоступна")
    return team,role


async def find(db:DB,team_id:str,id:str):
    item=await db.scalar(select(TeamTrainingTask).where(TeamTrainingTask.id==id,TeamTrainingTask.team_id==team_id).with_for_update())
    if not item:raise HTTPException(404,"Задача не найдена")
    return item


@router.get("")
async def list_tasks(team_id:str,db:DB,user:Reader):
    await visible_team(db,team_id,user)
    rows=(await db.scalars(select(TeamTrainingTask).where(TeamTrainingTask.team_id==team_id)
                           .order_by(TeamTrainingTask.created_at.desc()).limit(200))).all()
    return [await render(db,item) for item in rows]


@router.post("",status_code=201)
async def create(team_id:str,body:Create,db:DB,user:Writer):
    team=await require_role(db,team_id,user,{"captain","coach"},lock=True)
    if body.assignee_id and not await db.get(Membership,(team_id,body.assignee_id)):
        raise HTTPException(422,"Исполнитель должен быть участником состава")
    due=int(body.due_at.timestamp()) if body.due_at else None
    if due and due<=now():raise HTTPException(422,"Выберите будущий срок")
    t=TeamTrainingTask(team_id=team_id,author_id=user.id,assignee_id=body.assignee_id,title=body.title,
                       note=body.note,match_ref=body.match_ref,due_at=due)
    db.add(t)
    if body.assignee_id and body.assignee_id!=user.id:
        alert(db,body.assignee_id,f"{team.name}: назначена тренировочная задача","#team-training")
    await db.commit()
    return await render(db,t)


@router.patch("/{id}")
async def update(team_id:str,id:str,body:Update,db:DB,user:Writer):
    _,role=await visible_team(db,team_id,user)
    item=await find(db,team_id,id)
    if role not in ("captain","coach") and item.assignee_id!=user.id:
        raise HTTPException(403,"Выполнение отмечает исполнитель или тренер")
    item.completed=body.completed
    await db.commit()
    return await render(db,item)


@router.delete("/{id}")
async def remove(team_id:str,id:str,db:DB,user:Writer):
    await require_role(db,team_id,user,{"captain","coach"})
    item=await find(db,team_id,id)
    await db.delete(item);await db.commit()
    return {"ok":True}
