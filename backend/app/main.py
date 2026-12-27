import os
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.database import SessionLocal
from app.lol import router as lol_router
from app import demo
from app.platform.auth import router as auth_router
from app.platform.teams import router as teams_router
from app.platform.scrims import router as scrims_router
from app.platform.practice_queue import router as practice_queue_router
from app.platform.challenges import router as challenges_router
from app.platform.settings import router as settings_router
from app.platform.tournaments import router as tournaments_router
from app.platform.training import router as training_router
from app.platform.game_accounts import router as game_accounts_router
from app.platform.team_training import router as team_training_router
from app.platform.admin import router as admin_router

app = FastAPI(
    title="ScrimOps API",
    summary="Backend API for ScrimOps",
    description="Управление киберспортивной платформой ScrimOps",
    version="0.1.0",
)

app.include_router(lol_router)
app.include_router(auth_router)
app.include_router(teams_router)
app.include_router(scrims_router)
app.include_router(practice_queue_router)
app.include_router(challenges_router)
app.include_router(settings_router)
app.include_router(tournaments_router)
app.include_router(training_router)
app.include_router(game_accounts_router)
app.include_router(team_training_router)
app.include_router(admin_router)

@app.get("/health", summary="Проверка состояния сервиса")
async def health_check():
    return {"status": "ok"}


@app.get("/db-health", summary="Проверка подключения к базе данных")
async def db_health_check():
    try:
        async with SessionLocal() as session:
            result = await session.execute(text("SELECT 1"))
            return {"status": "ok", "database": result.scalar_one()}
    except (SQLAlchemyError, OSError):
        raise HTTPException(status_code=503, detail="База данных недоступна") from None


@app.get("/api/v1/players/{game_name}/{tag_line}", summary="Поиск аккаунта Riot")
async def get_player(
    game_name: str,
    tag_line: str,
    region: str = Query(default="europe", pattern="^(europe|americas|asia)$"),
):
    if demo.enabled():
        if region != "europe":
            raise HTTPException(404, "Демо доступно для региона Europe")
        p = demo.player(game_name, tag_line)
        return {k:p[k] for k in ("puuid","game_name","tag_line")} | {"source":"demo"}
    api_key = os.getenv("RIOT_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(status_code=503, detail="RIOT_API_KEY не задан в .env")

    url = (
        f"https://{region}.api.riotgames.com/riot/account/v1/accounts/by-riot-id/"
        f"{quote(game_name, safe='')}/{quote(tag_line, safe='')}"
    )
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url, headers={"X-Riot-Token": api_key})
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Не удалось связаться с Riot API") from None

    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="Аккаунт Riot не найден")
    if response.status_code in (401, 403):
        raise HTTPException(status_code=502, detail="Riot API отклонил ключ: проверьте RIOT_API_KEY")
    if response.status_code == 429:
        headers = {}
        if "Retry-After" in response.headers:
            headers["Retry-After"] = response.headers["Retry-After"]
        raise HTTPException(status_code=429, detail="Превышен лимит запросов Riot API", headers=headers)
    if not response.is_success:
        raise HTTPException(status_code=502, detail="Riot API вернул ошибку")
    try:
        account = response.json()
        return {
            "puuid": account["puuid"],
            "game_name": account.get("gameName"),
            "tag_line": account.get("tagLine"),
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(status_code=502, detail="Riot API вернул некорректные данные") from None
