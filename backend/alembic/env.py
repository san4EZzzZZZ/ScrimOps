"""Migrate only the new platform tables; existing Riot tables are preserved."""
import asyncio
from alembic import context
from app.database import engine
from app.platform.models import Base

target_metadata = Base.metadata

def offline():
    context.configure(url=engine.url, target_metadata=target_metadata,
        literal_binds=True, dialect_opts={"paramstyle":"named"})
    with context.begin_transaction():
        context.run_migrations()

def run(connection):
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True,
        # Existing legacy Riot tables are deliberately outside Alembic scope.
        include_object=lambda obj,name,type_,reflected,compare_to: not (
            type_=="table" and reflected and not name.startswith("scrim_") and name!="alembic_version"
        ))
    with context.begin_transaction():
        context.run_migrations()

async def online():
    async with engine.connect() as conn:
        await conn.run_sync(run)
    await engine.dispose()

if context.is_offline_mode():
    offline()
else:
    asyncio.run(online())
