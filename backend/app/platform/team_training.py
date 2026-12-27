"""Training tasks visible only to active members of a chosen team."""
from datetime import datetime
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from .auth import DB, Reader, Writer
from .models import TeamTrainingTask, TeamTrainingReport, TeamTrainingNote, Membership, User, now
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
        await alert(db,body.assignee_id,f"{team.name}: назначена тренировочная задача","#team-training")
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


class ReportInput(BaseModel):
    note:str=Field(min_length=1,max_length=2000)
    @field_validator("note")
    @classmethod
    def clean(cls,v):
        if not v.strip():raise ValueError("Добавьте отчёт")
        return v.strip()

class NoteInput(BaseModel):
    title:str=Field(min_length=2,max_length=100)
    note:str=Field(min_length=1,max_length=4000)
    match_ref:str=Field(default="",max_length=100)
    visible_to_team:bool=False
    @field_validator("title","note")
    @classmethod
    def clean(cls,v):
        if not v.strip():raise ValueError("Поле не должно быть пустым")
        return v.strip()

@router.patch("/{id}/details")
async def edit_task(team_id:str,id:str,body:Create,db:DB,user:Writer):
    await require_role(db,team_id,user,{"captain","coach"},lock=True)
    item=await find(db,team_id,id)
    if body.assignee_id and not await db.get(Membership,(team_id,body.assignee_id)):
        raise HTTPException(422,"Исполнитель должен быть участником состава")
    due=int(body.due_at.timestamp()) if body.due_at else None
    if due and due<=now() and due!=item.due_at:raise HTTPException(422,"Выберите будущий срок")
    previous=item.assignee_id
    for k in ("title","note","match_ref","assignee_id"):setattr(item,k,getattr(body,k))
    item.due_at=due
    if item.assignee_id and previous!=item.assignee_id and item.assignee_id!=user.id:
        await alert(db,item.assignee_id,"Назначена тренировочная задача","#team-training")
    await db.commit();return await render(db,item)

async def report_json(db,r):
    author=await db.get(User,r.user_id)
    return {"user_id":r.user_id,"author":author.display_name if author else "Участник","note":r.note,"updated_at":r.updated_at}

@router.get("/{id}/reports")
async def task_reports(team_id:str,id:str,db:DB,user:Reader):
    _,role=await visible_team(db,team_id,user)
    item=await db.get(TeamTrainingTask,id)
    if not item or item.team_id!=team_id:raise HTTPException(404,"Задача не найдена")
    stmt=select(TeamTrainingReport).where(TeamTrainingReport.task_id==id)
    if role not in ("captain","coach"):stmt=stmt.where(TeamTrainingReport.user_id==user.id)
    records=(await db.scalars(stmt.order_by(TeamTrainingReport.updated_at.desc()))).all()
    return [await report_json(db,r) for r in records]

@router.post("/{id}/reports")
async def submit_task_report(team_id:str,id:str,body:ReportInput,db:DB,user:Writer):
    team,_=await visible_team(db,team_id,user);item=await find(db,team_id,id)
    if item.assignee_id and item.assignee_id!=user.id:raise HTTPException(403,"Отчёт подаёт назначенный участник")
    entry=await db.get(TeamTrainingReport,(id,user.id))
    if entry:entry.note=body.note;entry.updated_at=now()
    else:
        entry=TeamTrainingReport(task_id=id,user_id=user.id,note=body.note);db.add(entry)
        if item.author_id!=user.id:await alert(db,item.author_id,f"{team.name}: получен отчёт по задаче","#team-training")
    await db.commit();return await report_json(db,entry)

async def render_note(db,n):
    author=await db.get(User,n.author_id)
    return {"id":n.id,"author_id":n.author_id,"author":author.display_name if author else "Тренер","title":n.title,"note":n.note,"match_ref":n.match_ref,"visible_to_team":n.visible_to_team,"created_at":n.created_at,"updated_at":n.updated_at}

@router.get("/notes")
async def notes(team_id:str,db:DB,user:Reader):
    _,role=await visible_team(db,team_id,user)
    stmt=select(TeamTrainingNote).where(TeamTrainingNote.team_id==team_id)
    if role not in ("captain","coach"):stmt=stmt.where(TeamTrainingNote.visible_to_team.is_(True))
    rows=(await db.scalars(stmt.order_by(TeamTrainingNote.updated_at.desc()).limit(200))).all()
    return [await render_note(db,n) for n in rows]

@router.post("/notes",status_code=201)
async def create_note(team_id:str,body:NoteInput,db:DB,user:Writer):
    await require_role(db,team_id,user,{"captain","coach"},lock=True)
    n=TeamTrainingNote(team_id=team_id,author_id=user.id,**body.model_dump());db.add(n);await db.commit();return await render_note(db,n)

async def editable_note(db,team_id,id,user):
    team=await require_role(db,team_id,user,{"captain","coach"})
    note=await db.scalar(select(TeamTrainingNote).where(TeamTrainingNote.id==id,TeamTrainingNote.team_id==team_id).with_for_update())
    if not note:raise HTTPException(404,"Заметка не найдена")
    if note.author_id!=user.id and team.captain_id!=user.id:raise HTTPException(403,"Заметку изменяет автор или капитан")
    return note

@router.patch("/notes/{id}")
async def edit_note(team_id:str,id:str,body:NoteInput,db:DB,user:Writer):
    n=await editable_note(db,team_id,id,user)
    for k,v in body.model_dump().items():setattr(n,k,v)
    n.updated_at=now();await db.commit();return await render_note(db,n)

@router.delete("/notes/{id}")
async def delete_note(team_id:str,id:str,db:DB,user:Writer):
    n=await editable_note(db,team_id,id,user);await db.delete(n);await db.commit();return {"ok":True}
