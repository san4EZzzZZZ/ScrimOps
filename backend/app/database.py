import os

from sqlalchemy import URL

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine
)

user = os.environ["POSTGRES_USER"]
password = os.environ["POSTGRES_PASSWORD"]
database = os.environ["POSTGRES_DB"]

DATABASE_URL = os.getenv("DATABASE_URL") or URL.create(
    "postgresql+asyncpg", username=user, password=password,
    host=os.getenv("POSTGRES_HOST", "db"), port=int(os.getenv("POSTGRES_PORT", "5432")), database=database
)

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    hide_parameters=True,
)

SessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)
