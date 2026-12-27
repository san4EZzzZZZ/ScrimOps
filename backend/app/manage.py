"""Local database operator CLI. Admin permission can never be self-assigned over HTTP."""
import argparse
import asyncio
from sqlalchemy import select
from app.database import SessionLocal,engine
from app.platform.models import User
from app.platform.db import init_schema

async def set_admin(email:str,allowed:bool):
    await init_schema()
    async with SessionLocal() as db:
        user=await db.scalar(select(User).where(User.email==email.strip().casefold()).with_for_update())
        if not user:raise SystemExit("Сначала зарегистрируйте аккаунт.")
        user.is_admin=allowed
        await db.commit()
    await engine.dispose()
    print("Права оператора " + ("выданы." if allowed else "отозваны."))

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["grant-admin","revoke-admin"])
    parser.add_argument("email")
    args=parser.parse_args()
    asyncio.run(set_admin(args.email,args.action=="grant-admin"))
