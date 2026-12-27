"""Synthetic PostgreSQL benchmark. Never run on a live or nonlocal database."""
import asyncio
import os
import math
import statistics
import time
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker

async def main():
    url=os.environ["SCRIMOPS_TEST_POSTGRES_URL"]
    target=make_url(url)
    if target.host not in ("localhost","127.0.0.1") or not (target.database or "").startswith("scrimops_test"):
        raise SystemExit("Use an isolated localhost scrimops_test database.")
    n=int(os.getenv("SCRIMOPS_BENCH_MATCHES","50000"))
    if not 100<=n<=200000:raise SystemExit("Range 100–200000 synthetic matches.")
    schema="scrimops_bench_"+uuid4().hex
    admin=create_async_engine(url)
    async with admin.begin() as db:await db.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine=create_async_engine(url,connect_args={"server_settings":{"search_path":schema}})
    sessions=async_sessionmaker(engine)
    try:
        # All rows are synthetic, directly generated in a new disposable schema.
        from app.lol import ensure_collector_tables
        from app.tier_store import ensure_tier_tables,materialize,read_tiers
        start=time.perf_counter()
        async with sessions.begin() as db:
            await ensure_collector_tables(db);await ensure_tier_tables(db)
            await db.execute(text("""INSERT INTO collector_match_archive(platform,match_id,payload,stats)
                SELECT 'ru','RU_'||g,'\\x'::bytea,'{}'::jsonb FROM generate_series(1,CAST(:n AS int)) g"""),{"n":n})
            await db.execute(text("""INSERT INTO tier_match(platform,match_id,patch,started_at,bans,eligible)
                SELECT 'ru','RU_'||g,'16.25',1760000000000+g*1000,ARRAY[1,2,3,4,5],true FROM generate_series(1,CAST(:n AS int)) g"""),{"n":n})
            await db.execute(text("""INSERT INTO tier_observation(platform,match_id,slot,champion_id,champion,role,win,ranked_tier)
                 SELECT 'ru','RU_'||g,s,1+mod(g*17+s*13,170),'Demo'||(1+mod(g*17+s*13,170)),
                 (ARRAY['TOP','JUNGLE','MIDDLE','BOTTOM','UTILITY'])[1+mod(s,5)],
                 (mod(g,2)=0)=(s<5),
                 CASE WHEN mod(g+s,4)=0 THEN NULL ELSE
                 (ARRAY['IRON','BRONZE','SILVER','GOLD','PLATINUM','EMERALD','DIAMOND','MASTER','GRANDMASTER','CHALLENGER'])[1+mod(g+s,10)] END
                 FROM generate_series(1,CAST(:n AS int)) g CROSS JOIN generate_series(0,9) s"""),{"n":n})
        loaded=time.perf_counter()-start
        start=time.perf_counter()
        async with sessions.begin() as db:await materialize(db,"ru","16.25")
        calc=time.perf_counter()-start
        times=[]
        for i in range(24):
            start=time.perf_counter()
            async with sessions() as db:
                data=await read_tiers(db,"ru","auto","ALL" if i%2 else "EMERALD_PLUS","MIDDLE")
                assert data["tiers"]
            times.append((time.perf_counter()-start)*1000)
        print(f"Synthetic {n:,} matches / {n*10:,} observations")
        print(f"Bulk fixture load: {loaded:.2f}s; all rank snapshots: {calc:.2f}s")
        print(f"Snapshot read median {statistics.median(times):.2f}ms; p95 {sorted(times)[math.ceil(len(times)*.95)-1]:.2f}ms")
    finally:
        await engine.dispose()
        async with admin.begin() as db:await db.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()
if __name__=="__main__":asyncio.run(main())
