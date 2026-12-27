"""Private training goals and match annotations, with owner-only visibility."""
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from .auth import DB, Reader, Writer
from .models import TrainingItem

router=APIRouter(prefix="/api/v1/training",tags=["Тренировки"])


class Create(BaseModel):
    kind: Literal["note","goal"]
    title: str=Field(min_length=2,max_length=100)
    note: str=Field(default="",max_length=2000)
    player_ref: str=Field(default="",max_length=80)
    match_id: str=Field(default="",max_length=100)
    minute: int|None=Field(default=None,ge=0,le=180)

    @field_validator("title")
    @classmethod
    def clean_title(cls,value):
        value=value.strip()
        if len(value)<2:raise ValueError("Заголовок слишком короткий")
        return value


class Update(BaseModel):
    completed: bool


def render(item:TrainingItem):
    return {"id":item.id,"kind":item.kind,"title":item.title,"note":item.note,"player_ref":item.player_ref,
            "match_id":item.match_id,"minute":item.minute,"completed":item.completed,"created_at":item.created_at}


async def owned(db:DB,user_id:str,item_id:str):
    item=await db.get(TrainingItem,item_id)
    if not item or item.user_id!=user_id:raise HTTPException(404,"Запись не найдена")
    return item


@router.get("")
async def list_items(db:DB,user:Reader):
    items=(await db.scalars(select(TrainingItem).where(TrainingItem.user_id==user.id)
                     .order_by(TrainingItem.created_at.desc()).limit(200))).all()
    return [render(item) for item in items]


@router.post("",status_code=201)
async def create(body:Create,db:DB,user:Writer):
    item=TrainingItem(user_id=user.id,**body.model_dump())
    db.add(item);await db.commit()
    return render(item)


@router.patch("/{id}")
async def update(id:str,body:Update,db:DB,user:Writer):
    item=await owned(db,user.id,id)
    if item.kind!="goal":raise HTTPException(422,"Отметка выполнения доступна только для целей")
    item.completed=body.completed
    await db.commit()
    return render(item)


@router.delete("/{id}")
async def delete(id:str,db:DB,user:Writer):
    item=await owned(db,user.id,id)
    await db.delete(item);await db.commit()
    return {"ok":True}
