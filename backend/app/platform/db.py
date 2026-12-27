"""Additive schema for the new modules, preserving all existing Riot tables."""
from collections.abc import AsyncIterator
import asyncio
import logging
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError
from fastapi import HTTPException
from app.database import SessionLocal, engine
from .models import Base

logger = logging.getLogger(__name__)
_schema_ready = False
_lock = asyncio.Lock()


async def init_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    async with _lock:
        if not _schema_ready:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            _schema_ready = True


async def get_db() -> AsyncIterator[AsyncSession]:
    try:
        await init_schema()
    except (SQLAlchemyError, OSError):
        logger.exception("Платформенная БД недоступна")
        raise HTTPException(503, "База данных временно недоступна") from None
    async with SessionLocal() as session:
        try:
            yield session
        finally:
            await session.rollback()
