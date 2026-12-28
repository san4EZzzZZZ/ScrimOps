"""Conservative shared Riot request pacing for API and collectors in one database.

Every request uses its broad routing cluster slot; no key is persisted. A Riot 429 pauses that cluster; key rejection pauses the whole deployment. This is a conservative floor, not a complete per-method
quota implementation or a substitute for approved Riot limits. Learned
application and endpoint spacing can only slow requests further.
"""
import asyncio
import math
import os
import re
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


# Only finite endpoint labels, never a request URL, Riot ID, PUUID or match ID.
def method_label(path):
    path=(path or "").split("?",1)[0]
    patterns=(
        (r"/lol/match/v5/matches/by-puuid/[^/]+/ids","match_list"),
        (r"/lol/match/v5/matches/[^/]+/timeline","match_timeline"),
        (r"/lol/match/v5/matches/[^/]+","match_detail"),
        (r"/lol/league/v4/entries/by-puuid/[^/]+","league_player"),
        (r"/lol/league/v4/entries/[^/]+/[^/]+/[^/]+","league_entries"),
        (r"/lol/league/v4/(?:master|grandmaster|challenger)leagues/by-queue/[^/]+","league_elite"),
        (r"/riot/account/v1/accounts/by-riot-id/[^/]+/[^/]+","account_lookup"),
        (r"/lol/summoner/v4/summoners/by-puuid/[^/]+","summoner_lookup"),
    )
    return next((label for pattern,label in patterns if re.fullmatch(pattern,path)),"other")


def limit_spacing(headers,stem):
    """Learn a conservative smooth interval from advertised request windows."""
    try:
        pairs=[tuple(map(int,part.split(":"))) for part in headers.get(stem,"").split(",") if part]
        if any(limit<=0 or not 1<=period<=86400 for limit,period in pairs):return 0.0
        return max((1.05*period/limit for limit,period in pairs),default=0.0)
    except (ValueError,TypeError,OverflowError):
        return 0.0


def limit_type(headers):
    kind=headers.get("X-Rate-Limit-Type","").lower().strip()
    return kind if kind in ("application","method","service") else "unknown"


async def _pace_rows(db,group,method):
    rows=(await db.execute(text("""SELECT method,spacing,last_at FROM riot_method_pace
        WHERE region=:r AND method IN ('application',:m) ORDER BY method FOR UPDATE"""),
        {"r":group,"m":method})).all()
    return rows


async def reserve_slot(sessions,spacing=None,host=None,method=None):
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
                if method is not None:
                    # Hold the regional lock until both pace slots are committed.
                    # Application observations affect every endpoint in the group.
                    for name in ("application",method):
                        await db.execute(text("""INSERT INTO riot_method_pace(region,method)
                            VALUES (:r,:m) ON CONFLICT DO NOTHING"""),{"r":group,"m":name})
                    rows=await _pace_rows(db,group,method)
                    ready=max([ready]+[r.last_at+r.spacing for r in rows])
                    if ready>stamp:return ready-stamp
                    await db.execute(text("""UPDATE riot_method_pace SET last_at=:now
                        WHERE region=:r AND method IN ('application',:m)"""),
                        {"r":group,"m":method,"now":stamp})
                await db.execute(text("UPDATE riot_region_gate SET next_at=:next WHERE region=:r"),{"r":group,"next":stamp+spacing})
            return 0
    except (SQLAlchemyError,OSError) as exc:raise GateUnavailable() from exc


async def wait_for_slot(sessions,max_wait=5,host=None,method=None):
    deadline=time.monotonic()+max_wait
    while True:
        remaining=await reserve_slot(sessions,host=host,method=method)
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


async def observe_limits(sessions,headers,host=None,method=None,status=None):
    """Keep the original conservative cluster cooldown, plus learned pacing.

    Every 429 still pauses the entire routing group for Retry-After. Learning
    only increases spacing; it never creates another quota or reduces waits.
    """
    seconds=observed_cooldown(headers)
    if seconds:await record_retry(sessions,seconds,host=host)
    if method is None:return
    group=route_group(host)
    kind=limit_type(headers)
    limited=status==429
    retry=retry_seconds(headers.get("Retry-After")) if limited else None
    if limited: # Persist immediately even if the telemetry write fails.
        await record_retry(sessions,retry,host=host)
    if group=="global":return
    try:
        async with sessions.begin() as db:
            for name,stem in (("application","X-App-Rate-Limit"),(method,"X-Method-Rate-Limit")):
                # The 429 header distinguishes application from method. A
                # service/unknown limit is conservatively learned on this method
                # while the full regional Retry-After still applies.
                adaptive=limited and ((kind=="application") == (name=="application"))
                learned=limit_spacing(headers,stem)
                await db.execute(text("""INSERT INTO riot_method_pace
                  (region,method,spacing,responses,limited,last_limit_type,retry_after)
                  VALUES (:r,:m,:spacing,:responses,:limited,:kind,:retry)
                  ON CONFLICT(region,method) DO UPDATE SET
                    spacing=GREATEST(riot_method_pace.spacing,EXCLUDED.spacing,
                      CASE WHEN :adapt THEN LEAST(10.0,GREATEST(:floor,riot_method_pace.spacing)*1.15) ELSE 0 END),
                    responses=riot_method_pace.responses+EXCLUDED.responses,
                    limited=riot_method_pace.limited+EXCLUDED.limited,
                    last_limit_type=COALESCE(EXCLUDED.last_limit_type,riot_method_pace.last_limit_type),
                    retry_after=COALESCE(EXCLUDED.retry_after,riot_method_pace.retry_after)"""),
                    {"r":group,"m":name,"spacing":max(learned,min(10.0,interval_seconds()*1.15) if adaptive else 0.0),
                     "responses":1 if name==method else 0,"limited":1 if name==method and limited else 0,
                     "kind":kind if name==method and limited else None,"retry":retry if name==method else None,
                     "adapt":adaptive,"floor":interval_seconds()})
    except (SQLAlchemyError,OSError) as exc:raise GateUnavailable() from exc


async def pace_diagnostics(db,host):
    rows=await db.execute(text("""SELECT method,round(spacing::numeric,3) AS spacing_seconds,
       responses,limited AS http_429,last_limit_type,retry_after
       FROM riot_method_pace WHERE region=:r ORDER BY method"""),{"r":route_group(host)})
    return [{**dict(row),"spacing_seconds":float(row["spacing_seconds"])} for row in rows.mappings()]
