"""Conservative shared Riot request pacing for API and collectors in one database.

Every request uses its broad routing cluster slot; no key is persisted. A Riot 429 pauses that cluster; key rejection pauses the whole deployment. This is a conservative floor, not a complete per-method
quota implementation or a substitute for approved Riot limits.
"""
import asyncio
import math
import os
import time
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError


class GateBusy(Exception):
    def __init__(self,seconds):self.seconds=max(1,math.ceil(seconds))

class GateUnavailable(Exception):pass


ROUTE_GROUPS={
    "europe":("europe","ru","euw1","eun1","tr1"),
    "americas":("americas","na1","br1","la1","la2"),
    "asia":("asia","kr","jp1"),
    "sea":("sea","oc1","sg2","ph2","tw2","th2","vn2"),
}

def route_group(host):
    host=(host or "").lower().split(".")[0]
    return next((region for region,shards in ROUTE_GROUPS.items() if host in shards),"global")


def interval_seconds():
    try:
        value=float(os.getenv("RIOT_SHARED_INTERVAL_SECONDS","1.3"))
        floor=.05 if os.getenv("RIOT_KEY_KIND")=="production" and os.getenv("RIOT_PRODUCT_APPROVED")=="1" else 1.3
        return max(floor,min(60.0,value)) if math.isfinite(value) else 1.3
    except (TypeError,ValueError):return 1.3


def retry_seconds(value):
    try:
        seconds=float(value)
        if math.isfinite(seconds):return max(1,min(86400,math.ceil(seconds)))
    except (ValueError,TypeError):pass
    return 30


async def reserve_slot(sessions,spacing=None,host=None):
    """Return 0 on reservation, or seconds until the next permitted attempt."""
    spacing=interval_seconds() if spacing is None else spacing
    try:
        async with sessions.begin() as db:
            await db.execute(text("INSERT INTO riot_shared_gate(id,next_at,cooldown_until) VALUES (1,0,0) ON CONFLICT(id) DO NOTHING"))
            group=route_group(host)
            stamp=float(await db.scalar(text("SELECT EXTRACT(EPOCH FROM clock_timestamp())")))
            if group=="global":
                row=(await db.execute(text("SELECT next_at,cooldown_until FROM riot_shared_gate WHERE id=1 FOR UPDATE"))).one()
                ready=max(row.next_at,row.cooldown_until)
                if ready>stamp:return ready-stamp
                await db.execute(text("UPDATE riot_shared_gate SET next_at=:next WHERE id=1"),{"next":stamp+spacing})
            else:
                # Shards within one broad routing cluster share the same conservative quota.
                global_pause=float(await db.scalar(text("SELECT cooldown_until FROM riot_shared_gate WHERE id=1")))
                if global_pause>stamp:return global_pause-stamp
                await db.execute(text("INSERT INTO riot_region_gate(region,next_at,cooldown_until) VALUES (:r,0,0) ON CONFLICT(region) DO NOTHING"),{"r":group})
                row=(await db.execute(text("SELECT next_at,cooldown_until FROM riot_region_gate WHERE region=:r FOR UPDATE"),{"r":group})).one()
                stamp=float(await db.scalar(text("SELECT EXTRACT(EPOCH FROM clock_timestamp())")))
                ready=max(row.next_at,row.cooldown_until)
                if ready>stamp:return ready-stamp
                await db.execute(text("UPDATE riot_region_gate SET next_at=:next WHERE region=:r"),{"r":group,"next":stamp+spacing})
            return 0
    except (SQLAlchemyError,OSError) as exc:raise GateUnavailable() from exc


async def wait_for_slot(sessions,max_wait=5,host=None):
    deadline=time.monotonic()+max_wait
    while True:
        remaining=await reserve_slot(sessions,host=host)
        if remaining<=0:return
        if time.monotonic()+remaining>deadline:raise GateBusy(remaining)
        await asyncio.sleep(max(.02,remaining))


async def record_retry(sessions,value,host=None):
    seconds=retry_seconds(value)
    try:
        async with sessions.begin() as db:
            await db.execute(text("INSERT INTO riot_shared_gate(id,next_at,cooldown_until) VALUES (1,0,0) ON CONFLICT(id) DO NOTHING"))
            group=route_group(host)
            if group=="global":
                await db.execute(text("UPDATE riot_shared_gate SET cooldown_until=GREATEST(cooldown_until,EXTRACT(EPOCH FROM clock_timestamp())+:seconds) WHERE id=1"),{"seconds":seconds})
            else:
                await db.execute(text("INSERT INTO riot_region_gate(region,next_at,cooldown_until) VALUES (:r,0,0) ON CONFLICT(region) DO NOTHING"),{"r":group})
                await db.execute(text("UPDATE riot_region_gate SET cooldown_until=GREATEST(cooldown_until,EXTRACT(EPOCH FROM clock_timestamp())+:seconds) WHERE region=:r"),{"r":group,"seconds":seconds})

    except (SQLAlchemyError,OSError) as exc:raise GateUnavailable() from exc
    return seconds


def observed_cooldown(headers):
    """Stop before exceeding an advertised application/method window.

    Conservative global pause for a saturated window; malformed/missing headers
    fall back to the minimum pacing and normal 429 handling.
    """
    cooldown=0
    for stem in ("X-App-Rate-Limit","X-Method-Rate-Limit"):
        try:
            limits={int(period):int(limit) for limit,period in
                    (part.split(":") for part in headers.get(stem,"").split(",") if part)}
            counts={int(period):int(count) for count,period in
                    (part.split(":") for part in headers.get(stem+"-Count","").split(",") if part)}
            for period,limit in limits.items():
                if period>0 and limit>0 and counts.get(period,0)>=limit:
                    cooldown=max(cooldown,min(period,86400))
        except (ValueError,TypeError):
            continue
    return cooldown


async def observe_limits(sessions,headers,host=None):
    seconds=observed_cooldown(headers)
    if seconds:await record_retry(sessions,seconds,host=host)
