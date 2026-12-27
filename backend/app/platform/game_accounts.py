"""Save public Riot ID references; no RSO or claim of ownership."""
from __future__ import annotations
import os
from urllib.parse import quote
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
import httpx
from app import demo
from app.riot_erasure import require_visible, fingerprints, document_fingerprints
from app.lol import PLATFORMS, riot_get, read_cached_profile
from .auth import DB, Reader, Writer
from .teams import Platform
from .models import GameLink, RiotErasureKey

router=APIRouter(prefix="/api/v1/game-accounts",tags=["Игровые профили"])


class Create(BaseModel):
    game_name: str=Field(min_length=1,max_length=80)
    tag_line: str=Field(min_length=1,max_length=24)
    platform: Platform
    lookup: bool=True

    @field_validator("game_name","tag_line")
    @classmethod
    def clean(cls,v):
        v=v.strip()
        if not v or "#" in v or any(ord(c)<32 for c in v):raise ValueError("Некорректный Riot ID")
        return v


def render(link:GameLink):
    return {"id":link.id,"game_name":link.game_name,"tag_line":link.tag_line,"platform":link.platform,
            "source":link.source,"verified":False,"created_at":link.created_at}


@router.get("/me")
async def list_links(db:DB,user:Reader):
    rows=(await db.scalars(select(GameLink).where(GameLink.user_id==user.id).order_by(GameLink.created_at.desc()).limit(30))).all()
    return [render(link) for link in rows]


@router.get("/latest-match")
async def latest_match(db:DB,user:Reader):
    """Use only already-saved profiles and existing local cache; never call Riot on the dashboard."""
    links=(await db.scalars(select(GameLink).where(GameLink.user_id==user.id).order_by(GameLink.created_at.desc()).limit(5))).all()
    candidates=[]
    for link in links:
        if demo.enabled():
            try:profile=demo.profile(link.game_name,link.tag_line,link.platform,1)
            except HTTPException:continue
        else:
            profile=await read_cached_profile(link.game_name,link.tag_line,link.platform,10)
        if not profile:continue
        for m in profile.get("matches",[]) or []:
            if not isinstance(m,dict) or not isinstance(m.get("started_at"),int):continue
            candidates.append({"link":render(link),"source":"demo" if demo.enabled() else "cache","updated_at":profile.get("updated_at"),
              "match":{k:m.get(k) for k in ("id","champion","champion_id","win","kills","deaths","assists","cs","duration_seconds","queue_id","started_at","role")}})
    return max(candidates,key=lambda x:x["match"]["started_at"]) if candidates else None


@router.post("",status_code=201)
async def add_link(body:Create,db:DB,user:Writer):
    name,tag=body.game_name,body.tag_line
    puuid=None
    source="manual"
    if not demo.enabled() and await db.scalar(select(RiotErasureKey.digest).where(RiotErasureKey.digest.in_(fingerprints(name=name,tag=tag))).limit(1)):
        raise HTTPException(404,"Данные недоступны")
    if body.lookup:
        if demo.enabled():
            p=demo.player(name,tag,body.platform)
            name,tag,puuid,source=p["game_name"],p["tag_line"],p["puuid"],"demo"
        else:
            key=os.getenv("RIOT_API_KEY","").strip()
            if not key:raise HTTPException(503,"Для проверки профиля нужен ключ Riot. Можно сохранить ссылку вручную.")
            shard,routing=PLATFORMS[body.platform]
            async with httpx.AsyncClient(timeout=10,headers={"X-Riot-Token":key}) as client:
                p=await riot_get(client,"europe" if routing=="sea" else routing,
                   f"/riot/account/v1/accounts/by-riot-id/{quote(name,safe='')}/{quote(tag,safe='')}")
                if not isinstance(p,dict) or not isinstance(p.get("puuid"),str):
                    raise HTTPException(502,"Riot не вернул идентификатор профиля")
                if await db.scalar(select(RiotErasureKey.digest).where(RiotErasureKey.digest.in_(document_fingerprints(p))).limit(1)):
                    raise HTTPException(404,"Данные недоступны")
                puuid=p["puuid"]
                await riot_get(client,shard,f"/lol/summoner/v4/summoners/by-puuid/{quote(puuid,safe='')}")
                name,tag,source=p.get("gameName") or name,p.get("tagLine") or tag,"riot_lookup"
    stmt=select(GameLink).where(GameLink.user_id==user.id,GameLink.platform==body.platform,
                    GameLink.name_key==name.casefold(),GameLink.tag_key==tag.casefold())
    existing=await db.scalar(stmt)
    if existing:
        if body.lookup:
            existing.source,existing.puuid=source,puuid
            await db.commit()
        return render(existing)
    item=GameLink(user_id=user.id,platform=body.platform,game_name=name,tag_line=tag,
                  name_key=name.casefold(),tag_key=tag.casefold(),puuid=puuid,source=source)
    db.add(item)
    try:await db.commit()
    except IntegrityError:
        await db.rollback()
        existing=await db.scalar(stmt)
        if existing:return render(existing)
        raise HTTPException(409,"Ссылка уже существует") from None
    return render(item)


@router.delete("/{id}")
async def remove_link(id:str,db:DB,user:Writer):
    item=await db.get(GameLink,id)
    if not item or item.user_id!=user.id:raise HTTPException(404,"Ссылка не найдена")
    await db.delete(item);await db.commit()
    return {"ok":True}
