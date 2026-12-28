"""Background discovery of ranked players and their recent matches.

This worker deliberately uses a conservative pace suitable for a development key.
Its queues and collected matches survive container restarts.
"""
import asyncio
import json
import logging
import os
import random
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote

import httpx
from sqlalchemy import text

from app.database import SessionLocal, engine
from app import demo
from app.riot_policy import public_match, deployment_errors, stored_identity_visible
from app.riot_erasure import is_suppressed, fingerprints, document_fingerprints, suppressed_keys
from app.lol import PLATFORMS, ensure_collector_tables, match_player_ids, normalize_match, pack_collector_match, save_players
from app.analytics_patch import normalize_patch
from app.tier_store import ensure_tier_tables,store_rank_page,project_match,refresh_platform,available_patches
from app.tier_engine import RANKS,QUEUES,RANK_WINDOW_MS
from app.riot_gate import route_group
from app.purchase_features import sampled,parse_timeline,PARSER_VERSION
from app.riot_gate import wait_for_slot,record_retry,retry_seconds,GateBusy,GateUnavailable,observe_limits,method_label
from app.arena_discovery import ArenaProbe,ensure_arena_tables,ENABLED as ARENA_ENABLED,INTERVAL as ARENA_INTERVAL
from app.lane_metrics import decode_lane,store_lane_sample,LANE_BUCKET_SQL
from app.builds import unpack_archive

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("collector")
TIERS = ("IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND")
DIVISIONS = ("IV", "III", "II", "I")
SEED_SOURCES = ([(tier, "IV") for tier in TIERS] +
                [(tier, None) for tier in ("MASTER", "GRANDMASTER", "CHALLENGER")] +
                [(tier, division) for division in DIVISIONS[1:] for tier in TIERS])
PLATFORM = os.getenv("COLLECTOR_PLATFORM", "ru").lower()
DELAY = max(0.0, min(60.0,float(os.getenv("COLLECTOR_DELAY_SECONDS","0"))))
HISTORY_DAYS=max(1,min(30,int(os.getenv("COLLECTOR_HISTORY_DAYS","14"))))
LIST_COUNT=max(10,min(100,int(os.getenv("COLLECTOR_LIST_COUNT","50"))))
DISCOVERY_EVERY=max(1,int(os.getenv("COLLECTOR_DISCOVERY_EVERY","8")))
# Extra League-V4 pages while Ranked is below its coverage target. The regular
# shared Riot gate and daily budget still apply; 0 disables timed refresh.
RANK_REFRESH_SECONDS=max(0,int(os.getenv("COLLECTOR_RANK_REFRESH_SECONDS","180")))
# Keep some broader historical discovery, but favor matches for which an
# official rank observation is temporally plausible. 1 restores full history.
RANKED_HISTORY_STRIDE=max(1,int(os.getenv("COLLECTOR_RANKED_HISTORY_STRIDE","4")))
SNAPSHOT_SECONDS=max(60,int(os.getenv("COLLECTOR_TIER_REFRESH_SECONDS","300")))
MAX_PLAYERS = max(1,int(os.getenv("COLLECTOR_MAX_PLAYERS","5000")))
MATCH_TARGET = max(1,int(os.getenv("COLLECTOR_MATCH_TARGET","50000")))
ARAM_TARGET=max(1,int(os.getenv("COLLECTOR_ARAM_MATCH_TARGET","25000")))
# Riot intentionally withholds public Mayhem match data. Keep old archive rows
# untouched; never request this mode or schedule repeated empty probes.
COLLECTION_ROTATION=(420,450)
ACTIVE_QUEUES=frozenset(COLLECTION_ROTATION)
ARAM_MAX_PLAYERS=max(1,min(25000,int(os.getenv("COLLECTOR_ARAM_MAX_PLAYERS","5000"))))
MAX_PATCH_MATCHES=max(MATCH_TARGET,int(os.getenv("COLLECTOR_MAX_MATCHES_PER_PATCH","150000")))
RANK_TARGET=max(0,int(os.getenv("COLLECTOR_RANK_OBSERVATIONS","10000")))
HIGH_RANK_TARGET=max(0,int(os.getenv("COLLECTOR_HIGH_RANK_OBSERVATIONS","3000")))
DAILY_REQUESTS = max(1,int(os.getenv("COLLECTOR_DAILY_REQUESTS","50000")))
TIMELINE_PERCENT=max(0,min(100,int(os.getenv("COLLECTOR_TIMELINE_PERCENT","5"))))
LANE_TIMELINE_PERCENT=max(0,min(100,int(os.getenv("COLLECTOR_LANE_TIMELINE_PERCENT","15"))))
LANE_BACKFILL_SECONDS=max(0,int(os.getenv("COLLECTOR_LANE_BACKFILL_SECONDS","180")))
_items_cache={}

async def patch_items(version):
    patch=normalize_patch(version)
    if patch in ("unknown","DEMO"):return None
    old=_items_cache.get(patch)
    if old and (old[1] is not None or time.monotonic()-old[0]<900):return old[1]
    result=None
    # No Riot API header on the Data Dragon client.
    try:
        async with httpx.AsyncClient(timeout=12) as dd:
            base="https://ddragon.leagueoflegends.com"
            response=await dd.get(base+"/api/versions.json");response.raise_for_status()
            versions=response.json();chosen=next((x for x in versions if isinstance(x,str) and x.startswith(patch+".")),None)
            if chosen:
                response=await dd.get(base+"/cdn/"+quote(chosen,safe="")+"/data/en_US/item.json");response.raise_for_status()
                values=response.json().get("data");result=values if isinstance(values,dict) else None
    except (httpx.HTTPError,ValueError,TypeError,AttributeError):
        log.warning("Patch item resources unavailable; skipping timeline for this patch")
    _items_cache[patch]=(time.monotonic(),result);return result

async def collect_timeline(riot,routing,match_id,info,normalized=None):
    if info.get("queueId")!=420:return
    purchase=sampled(match_id,TIMELINE_PERCENT)
    # A shared deterministic hash makes the two samples nested, so a match
    # selected by both modules consumes just one timeline request.
    lane=normalized is not None and normalized.get("duration_seconds",0)>=900 and sampled(match_id,LANE_TIMELINE_PERCENT)
    if not purchase and not lane:return
    patch=normalize_patch(info.get("gameVersion"))
    items=await patch_items(info.get("gameVersion")) if purchase else None
    if not lane and (not items or not isinstance(info.get("gameStartTimestamp"),int)):return
    try:
        timeline=await riot.get(routing,f"/lol/match/v5/matches/{quote(match_id,safe='')}/timeline")
        if lane:
            rows=decode_lane(normalized,timeline)
            async with SessionLocal.begin() as session:
                await store_lane_sample(session,PLATFORM,match_id,rows)
        features=parse_timeline(info,timeline,items) if purchase and items else []
        if features and isinstance(info.get("gameStartTimestamp"),int):
            async with SessionLocal.begin() as session:
                await session.execute(text("""INSERT INTO collector_timeline_features(platform,match_id,patch,started_at,parser_version,features)
                    VALUES (:p,:id,:patch,:started,:version,CAST(:features AS jsonb)) ON CONFLICT(platform,match_id) DO UPDATE SET patch=EXCLUDED.patch,started_at=EXCLUDED.started_at,parser_version=EXCLUDED.parser_version,features=EXCLUDED.features,collected_at=now()"""),
                    {"p":PLATFORM,"id":match_id,"patch":patch,"started":info["gameStartTimestamp"],"version":PARSER_VERSION,"features":json.dumps(features,ensure_ascii=False,separators=(",",":"))})
    except (httpx.HTTPError,ValueError,TypeError,KeyError,AttributeError):
        log.warning("Optional timeline could not be processed")


async def backfill_lane(riot,routing):
    """At most one historical timeline per invocation, same regional budget.

    Old purchase features do not contain the 15-minute frame; fetch only
    a deterministic sample of the latest observed patch. Never guess.
    """
    if not LANE_TIMELINE_PERCENT or not LANE_BACKFILL_SECONDS:return False
    async with SessionLocal() as db:
        patches=await available_patches(db,PLATFORM,420)
        if not patches:return False
        row=(await db.execute(text(f"""SELECT m.match_id,a.payload FROM tier_match m
            JOIN collector_match_archive a USING(platform,match_id)
            WHERE m.platform=:p AND m.queue_id=420 AND m.patch=:patch AND m.eligible
            AND CASE WHEN jsonb_typeof(a.stats->'duration_seconds')='number'
                THEN (a.stats->>'duration_seconds')::numeric>=900 ELSE false END
            AND {LANE_BUCKET_SQL}<:percent
            AND NOT EXISTS(SELECT 1 FROM lane_match_sample l WHERE l.platform=m.platform AND l.match_id=m.match_id)
            ORDER BY m.started_at DESC,m.match_id LIMIT 1"""),
            {"p":PLATFORM,"patch":patches[0],"percent":LANE_TIMELINE_PERCENT})).mappings().first()
    if not row:return False
    mid=row["match_id"];match=unpack_archive(bytes(row["payload"]))
    shard=PLATFORMS[PLATFORM][0].upper()+"_"
    if not match or not re.fullmatch(re.escape(shard)+r"[0-9]{1,20}",mid) or await is_suppressed(document_fingerprints(match),SessionLocal):
        async with SessionLocal.begin() as db:await store_lane_sample(db,PLATFORM,mid,[])
        return False
    timeline=await riot.get(routing,f"/lol/match/v5/matches/{quote(mid,safe='')}/timeline")
    async with SessionLocal.begin() as db:
        await store_lane_sample(db,PLATFORM,mid,decode_lane(match,timeline))
    return True


def cooldown_days(empty_scans):
    return 30 if empty_scans>=5 else 7 if empty_scans>=3 else 1


async def init_policy():
    # Add scheduling columns without deleting any of the existing archive or queue.
    async with SessionLocal.begin() as session:
        await ensure_collector_tables(session)
        await ensure_tier_tables(session)
        await ensure_arena_tables(session)
        await session.execute(text("ALTER TABLE collector_queue ADD COLUMN IF NOT EXISTS next_check_at TIMESTAMPTZ"))
        await session.execute(text("ALTER TABLE collector_queue ADD COLUMN IF NOT EXISTS empty_scans INTEGER NOT NULL DEFAULT 0"))
        await session.execute(text("ALTER TABLE collector_queue ADD COLUMN IF NOT EXISTS last_discovery_at BIGINT"))
        await session.execute(text("ALTER TABLE collector_queue ADD COLUMN IF NOT EXISTS seed_tier TEXT"))
        await session.execute(text("ALTER TABLE collector_progress ADD COLUMN IF NOT EXISTS player_cursor INTEGER NOT NULL DEFAULT 0"))
        await session.execute(text("CREATE INDEX IF NOT EXISTS ix_seed_due ON collector_queue(platform,next_check_at,processed_at)"))
        await session.execute(text("""CREATE TABLE IF NOT EXISTS collector_daily_requests (
            platform TEXT NOT NULL, utc_day DATE NOT NULL, requests INTEGER NOT NULL,
            PRIMARY KEY (platform, utc_day))"""))


async def reserve_request(host=None):
    # Includes retries and persists across restarts. Applies to this worker, not interactive API.
    async with SessionLocal.begin() as session:
        result=await session.execute(text("""INSERT INTO collector_daily_requests (platform,utc_day,requests)
            VALUES (:p,(now() AT TIME ZONE 'UTC')::date,1)
            ON CONFLICT (platform,utc_day) DO UPDATE SET requests=collector_daily_requests.requests+1
            WHERE collector_daily_requests.requests < :limit RETURNING requests"""),{"p":route_group(host or PLATFORMS[PLATFORM][1]),"limit":DAILY_REQUESTS})
        return result.scalar_one_or_none() is not None


async def patch_plan(queue_id=420):
    """Target overall sample, then fill missing official-rank coverage with a hard cap."""
    if queue_id not in ACTIVE_QUEUES:return 0,[]
    async with SessionLocal() as db:
        patches=await available_patches(db,PLATFORM,queue_id)
        target={420:MATCH_TARGET,450:ARAM_TARGET}[queue_id]
        if not patches:return target,[]
        patch=patches[0]
        n=await db.scalar(text("SELECT count(*) FROM tier_match WHERE platform=:p AND patch=:patch AND queue_id=:queue AND eligible"),{"p":PLATFORM,"patch":patch,"queue":queue_id})
        if n<target:return target-n,[]
        if queue_id!=420:return 0,[]
        if n>=MAX_PATCH_MATCHES:return 0,[]
        rows=(await db.execute(text("""SELECT rank_filter,COALESCE((payload->>'observations')::bigint,0)
             FROM tier_snapshot WHERE platform=:p AND queue_id=420 AND patch=:patch AND rank_filter=ANY(CAST(:ranks AS text[]))"""),
            {"p":PLATFORM,"patch":patch,"ranks":list(RANKS)})).all()
        counts=dict(rows)
        targets={r:HIGH_RANK_TARGET if r in ("MASTER","GRANDMASTER","CHALLENGER") else RANK_TARGET for r in RANKS}
        missing=[r for r,target in targets.items() if target and counts.get(r,0)<target]
        missing.sort(key=lambda r:counts.get(r,0)/targets[r])
        return (MAX_PATCH_MATCHES-n,missing) if missing else (0,[])


async def remaining_matches():
    return (await patch_plan())[0]


async def finish_player(puuid,new_matches):
    async with SessionLocal.begin() as session:
        result=await session.execute(text("SELECT empty_scans FROM collector_queue WHERE platform=:p AND puuid=:id FOR UPDATE"),{"p":PLATFORM,"id":puuid})
        previous=result.scalar_one()
        streak=0 if new_matches else previous+1
        await session.execute(text("""UPDATE collector_queue SET processed_at=now(),empty_scans=:streak,
            next_check_at=now()+make_interval(days=>:days) WHERE platform=:p AND puuid=:id"""),
            {"p":PLATFORM,"id":puuid,"streak":streak,"days":cooldown_days(streak)})
        await session.execute(text("UPDATE collector_progress SET last_activity=now() WHERE platform=:p"),{"p":PLATFORM})


async def set_state(state):
    async with SessionLocal.begin() as session:
        await ensure_collector_tables(session)
        await session.execute(text("""
            INSERT INTO collector_progress (platform, state) VALUES (:platform, :state)
            ON CONFLICT (platform) DO UPDATE SET state = EXCLUDED.state, last_activity = now()
        """), {"platform": PLATFORM, "state": state})


class RiotCollector:
    def __init__(self, client):
        self.client = client
        self.next_request = 0.0

    async def get(self, host, path):
        method=method_label(path)
        while True:
            await asyncio.sleep(max(0,self.next_request-time.monotonic()))
            try:
                await wait_for_slot(SessionLocal,max_wait=15,host=host,method=method)
            except GateBusy as exc:
                await set_state("rate_limited");await asyncio.sleep(min(60,exc.seconds));continue
            except GateUnavailable:
                log.warning("Shared Riot gate unavailable; no outbound request")
                await asyncio.sleep(30);continue
            if not await reserve_request(host):
                await set_state("budget_wait")
                await asyncio.sleep(300)
                continue
            self.next_request = time.monotonic() + DELAY
            try:
                response = await self.client.get(f"https://{host}.api.riotgames.com{path}")
            except httpx.RequestError:
                await set_state("network_wait")
                await asyncio.sleep(30)
                continue
            try:await observe_limits(SessionLocal,response.headers,host=host,method=method,status=response.status_code)
            except GateUnavailable:
                await set_state("rate_limited");await asyncio.sleep(30);continue
            if response.status_code == 429:
                delay=retry_seconds(response.headers.get("Retry-After"))
                try:await record_retry(SessionLocal,delay,host=host)
                except GateUnavailable:log.warning("Could not persist Riot cooldown")
                log.warning("Riot rate limit; waiting %s seconds (method=%s)", delay,method)
                await set_state("rate_limited")
                await asyncio.sleep(delay + 1)
                continue
            if response.status_code in (401, 403):
                log.warning("Riot key rejected; check RIOT_API_KEY and restart collector")
                await set_state("key_rejected")
                try:await record_retry(SessionLocal,300)
                except GateUnavailable:pass
                await asyncio.Event().wait()  # Restart deliberately after correcting the key.
                continue
            if response.status_code in (500, 502, 503, 504):
                await set_state("riot_unavailable")
                await asyncio.sleep(30)
                continue
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()


async def seed_players(riot, shard):
    """Round-robin rank/division pages. Store every eligible rank; sample seed histories."""
    sources=[{"p":PLATFORM,"source":tier+":"+(division or "-")} for tier,division in SEED_SOURCES]
    async with SessionLocal.begin() as db:
        await db.execute(text("INSERT INTO collector_seed_cursor(platform,source) VALUES (:p,:source) ON CONFLICT DO NOTHING"),sources)
        cursor=(await db.execute(text("""SELECT source,next_page FROM collector_seed_cursor WHERE platform=:p
          ORDER BY last_scan NULLS FIRST,source LIMIT 1"""),{"p":PLATFORM})).mappings().one()
    tier,division=cursor["source"].split(":");division=None if division=="-" else division
    page=cursor["next_page"]
    await set_state("discovering_players")
    if division is None:
        data=await riot.get(shard,f"/lol/league/v4/{tier.lower()}leagues/by-queue/RANKED_SOLO_5x5")
        entries=(data or {}).get("entries",[])
    else:
        entries=await riot.get(shard,f"/lol/league/v4/entries/RANKED_SOLO_5x5/{tier}/{division}?page={page}") or []
    entries=[e for e in entries if isinstance(e,dict) and isinstance(e.get("puuid"),str) and e["puuid"]]
    blocked=await suppressed_keys(set().union(*(fingerprints(puuid=e["puuid"]) for e in entries)),SessionLocal)
    players=[e for e in entries if not blocked.intersection(fingerprints(puuid=e["puuid"]))]
    stamp=int(time.time()*1000)
    async with SessionLocal.begin() as db:
        await store_rank_page(db,PLATFORM,players,tier,division,stamp)
        await db.execute(text("""UPDATE collector_seed_cursor SET next_page=:page,last_scan=now()
          WHERE platform=:p AND source=:source"""),{"p":PLATFORM,"source":cursor["source"],"page":page+1 if division and entries else 1})
        # Replace long-inactive/old processed seeds, not unprocessed players. Keep the queue bounded.
        count=await db.scalar(text("SELECT count(*) FROM collector_queue WHERE platform=:p"),{"p":PLATFORM})
        room=max(0,MAX_PLAYERS-count)
        if room<100:
            # Prefer rotating already scanned players of this stratum; avoid exhausting rarer strata.
            removed=await db.execute(text("""DELETE FROM collector_queue q USING (
               SELECT puuid FROM collector_queue WHERE platform=:p AND processed_at IS NOT NULL
                 AND (empty_scans>=3 OR (seed_tier=:tier AND processed_at<now()-interval '1 day'))
                 AND NOT EXISTS(SELECT 1 FROM collector_pending m WHERE m.platform=:p AND m.seed_puuid=collector_queue.puuid)
               ORDER BY empty_scans DESC,processed_at LIMIT :lim) old
               WHERE q.platform=:p AND q.puuid=old.puuid RETURNING q.puuid"""),{"p":PLATFORM,"tier":tier,"lim":100-room})
            room+=len(removed.scalars().all())
        random.shuffle(players)
        batch=[{"p":PLATFORM,"puuid":e["puuid"],"tier":tier} for e in players[:min(room,100)]]
        if batch:
            await db.execute(text("""INSERT INTO collector_queue(platform,puuid,seed_tier) VALUES (:p,:puuid,:tier)
              ON CONFLICT(platform,puuid) DO UPDATE SET seed_tier=EXCLUDED.seed_tier"""),batch)
        await db.execute(text("UPDATE collector_progress SET seed_index=seed_index+1,pages=pages+1,last_activity=now() WHERE platform=:p"),{"p":PLATFORM})
    log.info("Seed page %s %s page %s; %s rank observations, %s candidates",tier,division,page,len(players),len(batch))
    return bool(players)


async def add_aram_seeds(db,match):
    """Expand only from actually observed public, visible ARAM participants.

    No player names, rank linkage or match identity are stored in the seed pool.
    The canonical archived data is not scanned again for discovery.
    """
    if match.get("queue_id")!=450:return 0
    candidates=list({p["puuid"] for p in match.get("participants",[])
        if isinstance(p,dict) and isinstance(p.get("puuid"),str) and p["puuid"]
        and stored_identity_visible(p)})
    if not candidates:return 0
    random.shuffle(candidates)
    params={"p":PLATFORM,"ids":candidates}
    existing=set((await db.execute(text("""UPDATE collector_aram_seed SET last_seen_at=now()
        WHERE platform=:p AND puuid=ANY(CAST(:ids AS text[])) RETURNING puuid"""),params)).scalars())
    new=[pid for pid in candidates if pid not in existing]
    if not new:return 0
    size=await db.scalar(text("SELECT count(*) FROM collector_aram_seed WHERE platform=:p"),{"p":PLATFORM})
    room=max(0,ARAM_MAX_PLAYERS-size)
    if room<len(new):
        # Only retire old scanned, inactive IDs, never a seed with pending work.
        removed=await db.execute(text("""DELETE FROM collector_aram_seed a USING (
            SELECT puuid FROM collector_aram_seed q WHERE platform=:p
            AND last_discovery_at IS NOT NULL AND empty_scans>=3
            AND last_seen_at<now()-interval '7 days'
            AND NOT EXISTS(SELECT 1 FROM collector_pending m WHERE m.platform=q.platform AND m.seed_puuid=q.puuid AND m.queue_id=450)
            ORDER BY last_seen_at LIMIT :lim) old WHERE a.platform=:p AND a.puuid=old.puuid RETURNING a.puuid"""),
            {"p":PLATFORM,"lim":len(new)-room})
        room+=len(removed.scalars().all())
    if not room:return 0
    result=await db.execute(text("""INSERT INTO collector_aram_seed(platform,puuid,last_discovery_at,next_check_at,empty_scans)
        SELECT :p,u.pid,s.last_discovery_at,s.next_check_at,COALESCE(s.empty_scans,0)
        FROM unnest(CAST(:ids AS text[])) u(pid)
        LEFT JOIN collector_mode_scan s ON s.platform=:p AND s.puuid=u.pid AND s.queue_id=450
        ON CONFLICT DO NOTHING RETURNING puuid"""),{"p":PLATFORM,"ids":new[:room]})
    return len(result.scalars().all())


async def next_player(force=False,priority=(),queue_id=420,prefer_aram_pool=True,prefer_fresh_rank=False):
    """Ranked and ARAM have independent discovery queues and cooldowns."""
    if queue_id not in ACTIVE_QUEUES:return None
    ranks=[*RANKS,"UNKNOWN"]
    async with SessionLocal.begin() as db:
        if queue_id==450:
            pool_sql="""SELECT q.puuid FROM collector_aram_seed q WHERE q.platform=:p
                AND (:force OR COALESCE(q.next_check_at,now())<=now())
                ORDER BY q.last_discovery_at ASC NULLS FIRST,random() LIMIT 1"""
            ranked_sql="""SELECT q.puuid FROM collector_queue q
                LEFT JOIN collector_mode_scan s ON s.platform=q.platform AND s.puuid=q.puuid AND s.queue_id=450
                WHERE q.platform=:p AND (:force OR COALESCE(s.next_check_at,now())<=now())
                AND NOT EXISTS(SELECT 1 FROM collector_aram_seed a WHERE a.platform=q.platform AND a.puuid=q.puuid)
                ORDER BY s.last_discovery_at ASC NULLS FIRST,q.added_at,random() LIMIT 1"""
            # Preserve some independent ranked-seed exploration to mitigate snowball bias.
            order=(pool_sql,ranked_sql) if prefer_aram_pool else (ranked_sql,pool_sql)
            for sql in order:
                pid=await db.scalar(text(sql),{"p":PLATFORM,"force":force})
                if pid:return pid
            return None
        cursor=await db.scalar(text("SELECT player_cursor FROM collector_progress WHERE platform=:p"),{"p":PLATFORM}) or 0
        row=(await db.execute(text("""SELECT q.puuid,COALESCE(seed_tier,'UNKNOWN') AS tier FROM collector_queue q
          WHERE platform=:p AND (:force OR COALESCE(next_check_at,processed_at+interval '24 hours',now())<=now())
          ORDER BY CASE WHEN seed_tier=ANY(CAST(:priority AS text[])) THEN 0 ELSE 1 END,
                     mod(COALESCE(array_position(CAST(:ranks AS text[]),COALESCE(seed_tier,'UNKNOWN')),11)-1-:cursor+11,11),
                     CASE WHEN :fresh AND EXISTS (SELECT 1 FROM collector_rank_snapshots r
                       WHERE r.platform=q.platform AND r.puuid=q.puuid AND r.observed_at>=:cutoff) THEN 0
                          WHEN :fresh THEN 1 ELSE 0 END,
                     processed_at ASC NULLS FIRST,added_at,random() LIMIT 1"""),
            {"p":PLATFORM,"force":force,"ranks":ranks,"cursor":cursor,"priority":list(priority),
             "fresh":prefer_fresh_rank,"cutoff":int(time.time()*1000)-RANK_WINDOW_MS})).mappings().first()
        if not row:return None
        await db.execute(text("UPDATE collector_progress SET player_cursor=:cursor WHERE platform=:p"),
            {"p":PLATFORM,"cursor":(ranks.index(row["tier"])+1)%len(ranks) if row["tier"] in ranks else 0})
        return row["puuid"]


def ranked_recent_only(scan_number,priority=(),stride=None):
    """Three out of four scans default to recent games; do not narrow ARAM."""
    stride=RANKED_HISTORY_STRIDE if stride is None else max(1,stride)
    return bool(priority) or scan_number%stride!=0


def rank_page_due(processed,queue_id,remaining,now,next_refresh):
    return processed>=DISCOVERY_EVERY or (
        queue_id==420 and remaining>0 and RANK_REFRESH_SECONDS>0 and now>=next_refresh)


async def discover_matches(riot,routing,puuid,probe=False,recent_only=False,queue_id=420):
    if queue_id not in ACTIVE_QUEUES:return 0
    if await is_suppressed(fingerprints(puuid=puuid),SessionLocal):
        if queue_id==450:
            async with SessionLocal.begin() as db:
                await db.execute(text("DELETE FROM collector_aram_seed WHERE platform=:p AND puuid=:id"),{"p":PLATFORM,"id":puuid})
        return 0
    await set_state("discovering_matches")
    async with SessionLocal() as db:
        if queue_id==420:
            last=await db.scalar(text("SELECT last_discovery_at FROM collector_queue WHERE platform=:p AND puuid=:id"),{"p":PLATFORM,"id":puuid})
        else:
            pooled=(await db.execute(text("SELECT last_discovery_at FROM collector_aram_seed WHERE platform=:p AND puuid=:id"),{"p":PLATFORM,"id":puuid})).first()
            last=pooled[0] if pooled is not None else await db.scalar(text("SELECT last_discovery_at FROM collector_mode_scan WHERE platform=:p AND puuid=:id AND queue_id=:queue"),{"p":PLATFORM,"id":puuid,"queue":queue_id})
    now=int(time.time())
    start=max(now-(2 if recent_only else HISTORY_DAYS)*86400,(last or 0)//1000-7200)
    list_count=5 if probe else LIST_COUNT
    ids=await riot.get(routing,f"/lol/match/v5/matches/by-puuid/{quote(puuid,safe='')}/ids?startTime={start}&endTime={now}&queue={queue_id}&start=0&count={list_count}")
    if not isinstance(ids,list):ids=[]
    shard=PLATFORMS[PLATFORM][0].upper()+"_"
    ids=list(dict.fromkeys(mid for mid in ids if isinstance(mid,str) and re.fullmatch(re.escape(shard)+r"[0-9]{1,20}",mid)))[:LIST_COUNT]
    async with SessionLocal.begin() as db:
        inserted=await db.execute(text("""INSERT INTO collector_pending(platform,match_id,seed_puuid,ordinal,queue_id)
          SELECT :p,id,:seed,ord,:queue FROM unnest(CAST(:ids AS text[])) WITH ORDINALITY AS u(id,ord)
          WHERE NOT EXISTS(SELECT 1 FROM collector_match_archive a WHERE a.platform=:p AND a.match_id=id)
            AND NOT EXISTS(SELECT 1 FROM collector_matches a WHERE a.platform=:p AND a.match_id=id)
            AND NOT EXISTS(SELECT 1 FROM collector_rejected r WHERE r.platform=:p AND r.match_id=id AND r.rejected_at>now()-interval '30 days')
          ON CONFLICT DO NOTHING RETURNING match_id"""),{"p":PLATFORM,"ids":ids,"seed":puuid,"queue":queue_id})
        count=len(inserted.scalars().all())
        if queue_id==420:
            await db.execute(text("UPDATE collector_queue SET last_discovery_at=:stamp WHERE platform=:p AND puuid=:id"),{"p":PLATFORM,"id":puuid,"stamp":now*1000})
        else:
            params={"p":PLATFORM,"id":puuid,"queue":queue_id}
            pooled=(await db.execute(text("SELECT empty_scans FROM collector_aram_seed WHERE platform=:p AND puuid=:id"),params)).first()
            previous=pooled[0] if pooled is not None else (await db.scalar(text("SELECT empty_scans FROM collector_mode_scan WHERE platform=:p AND puuid=:id AND queue_id=:queue"),params) or 0)
            streak=0 if count else previous+1
            params.update(stamp=now*1000,days=cooldown_days(streak),streak=streak)
            if pooled is not None:
                await db.execute(text("""UPDATE collector_aram_seed SET last_discovery_at=:stamp,next_check_at=now()+make_interval(days=>:days),empty_scans=:streak
                  WHERE platform=:p AND puuid=:id"""),params)
            else:
                await db.execute(text("""INSERT INTO collector_mode_scan(platform,puuid,queue_id,last_discovery_at,next_check_at,empty_scans)
                  VALUES (:p,:id,:queue,:stamp,now()+make_interval(days=>:days),:streak)
                  ON CONFLICT(platform,puuid,queue_id) DO UPDATE SET last_discovery_at=EXCLUDED.last_discovery_at,next_check_at=EXCLUDED.next_check_at,empty_scans=EXCLUDED.empty_scans"""),params)
    if queue_id==420:await finish_player(puuid,count)
    return count


async def drain_pending(riot,routing,remaining,limit=25,latest_first=False,queue_id=420):
    """Pending IDs survive process failure. Archive + projection + queue removal are one transaction."""
    if queue_id not in ACTIVE_QUEUES:return remaining
    async with SessionLocal() as db:
        order="DESC" if latest_first else "ASC"
        pending=(await db.execute(text(f"""SELECT match_id,seed_puuid FROM collector_pending WHERE platform=:p AND queue_id=:queue
                  ORDER BY added_at {order},ordinal,match_id LIMIT :lim"""),{"p":PLATFORM,"queue":queue_id,"lim":max(0,min(remaining,limit))})).mappings().all()
    if pending:await set_state("collecting_matches")
    for row in pending:
        mid,puuid=row["match_id"],row["seed_puuid"]
        if remaining<=0:break
        async with SessionLocal() as db:
            exists=await db.scalar(text("""SELECT 1 WHERE EXISTS(SELECT 1 FROM collector_match_archive WHERE platform=:p AND match_id=:id)
                OR EXISTS(SELECT 1 FROM collector_matches WHERE platform=:p AND match_id=:id)"""),{"p":PLATFORM,"id":mid})
        if exists:
            async with SessionLocal.begin() as db:await db.execute(text("DELETE FROM collector_pending WHERE platform=:p AND match_id=:id"),{"p":PLATFORM,"id":mid})
            continue
        response=await riot.get(routing,f"/lol/match/v5/matches/{quote(mid,safe='')}")
        info=response.get("info",{}) if isinstance(response,dict) else {}
        participants=info.get("participants",[])
        if not isinstance(participants,list):participants=[]
        owner=next((p for p in participants if isinstance(p,dict) and p.get("puuid")==puuid),None)
        target_shard=PLATFORMS[PLATFORM][0].upper()
        valid=(public_match(info) and info.get("queueId")==queue_id and info.get("gameDuration",0)>=300
               and isinstance(info.get("gameStartTimestamp"),int) and owner and len(participants)==10
               and all(isinstance(p,dict) for p in participants)
               and (not isinstance(response,dict) or not isinstance(response.get("metadata"),dict) or response["metadata"].get("matchId",mid)==mid)
               and (not info.get("platformId") or str(info["platformId"]).upper()==target_shard)
               and not await is_suppressed(document_fingerprints(info),SessionLocal))
        if not valid:
            async with SessionLocal.begin() as db:
                await db.execute(text("""INSERT INTO collector_rejected(platform,match_id) VALUES (:p,:id)
                  ON CONFLICT(platform,match_id) DO UPDATE SET rejected_at=now()"""),{"p":PLATFORM,"id":mid})
                await db.execute(text("DELETE FROM collector_pending WHERE platform=:p AND match_id=:id"),{"p":PLATFORM,"id":mid})
            continue
        normalized=normalize_match(mid,info,puuid)
        payload,stats=pack_collector_match(normalized)
        new=False
        async with SessionLocal.begin() as db:
            insertion=await db.execute(text("""INSERT INTO collector_match_archive(platform,match_id,payload,stats)
              VALUES (:p,:id,:payload,CAST(:stats AS jsonb)) ON CONFLICT DO NOTHING RETURNING match_id"""),
                {"p":PLATFORM,"id":mid,"payload":payload,"stats":json.dumps(stats,ensure_ascii=False,separators=(",",":"))})
            if insertion.scalar_one_or_none():
                eligible=await project_match(db,PLATFORM,mid,normalized)
                if eligible and queue_id==450:await add_aram_seeds(db,normalized)
                new=True;remaining-=1
            await db.execute(text("DELETE FROM collector_pending WHERE platform=:p AND match_id=:id"),{"p":PLATFORM,"id":mid})
        if new:await collect_timeline(riot,routing,mid,info,normalized)
    return remaining


async def collect_player(riot,routing,puuid,remaining,recent_only=False,queue_id=420):
    await discover_matches(riot,routing,puuid,recent_only=recent_only,queue_id=queue_id)
    return await drain_pending(riot,routing,remaining,limit=LIST_COUNT,queue_id=queue_id)


async def copy_legacy(db,limit=250):
    """Copy only missing legacy records; old rows/archives are preserved."""
    rows=(await db.execute(text("""SELECT m.match_id,m.data,m.collected_at FROM collector_matches m
       WHERE m.platform=:p AND NOT EXISTS (SELECT 1 FROM collector_match_archive a WHERE a.platform=m.platform AND a.match_id=m.match_id)
       ORDER BY m.collected_at DESC LIMIT :lim"""),{"p":PLATFORM,"lim":limit})).mappings().all()
    for row in rows:
        payload,stats=pack_collector_match(row["data"])
        await db.execute(text("""INSERT INTO collector_match_archive(platform,match_id,payload,stats,collected_at)
          VALUES (:p,:id,:payload,CAST(:stats AS jsonb),:collected) ON CONFLICT DO NOTHING"""),
          {"p":PLATFORM,"id":row["match_id"],"payload":payload,"stats":json.dumps(stats,ensure_ascii=False),"collected":row["collected_at"]})
    return len(rows)


async def refresh():
    async with SessionLocal.begin() as db:
        await copy_legacy(db)
        await refresh_platform(db,PLATFORM)
        # These are retry markers, never archived match data.
        await db.execute(text("DELETE FROM collector_rejected WHERE platform=:p AND rejected_at<now()-interval '30 days'"),{"p":PLATFORM})


async def snapshot_loop():
    while True:
        try:await refresh()
        except asyncio.CancelledError:raise
        except Exception as exc:log.warning("Snapshot refresh delayed: %s",type(exc).__name__)
        await asyncio.sleep(SNAPSHOT_SECONDS)


async def run_worker():
    await init_policy()
    await set_state("starting")
    snapshots=asyncio.create_task(snapshot_loop())
    try:
        key=os.getenv("RIOT_API_KEY","").strip()
        if not key:
            await set_state("missing_key")
            log.warning("RIOT_API_KEY missing; no live requests. Restart after configuration.")
            await asyncio.Event().wait();return
        shard,routing=PLATFORMS[PLATFORM]
        async with httpx.AsyncClient(timeout=15,headers={"X-Riot-Token":key}) as client:
            riot=RiotCollector(client)
            arena=ArenaProbe(SessionLocal,PLATFORM,shard,routing,client,reserve_request) if ARENA_ENABLED else None
            next_arena=0.0
            next_lane=time.monotonic()+LANE_BACKFILL_SECONDS
            processed=DISCOVERY_EVERY
            last_probe={q:0.0 for q in ACTIVE_QUEUES}
            # Independent active modes share the existing single regional quota.
            rotation=COLLECTION_ROTATION;turn=0;aram_seed_turn=0;ranked_seed_turn=0
            next_rank_refresh=0.0
            idle=0
            while True:
                queue_id=rotation[turn%len(rotation)];turn+=1
                try:
                    if arena and time.monotonic()>=next_arena:
                        next_arena=time.monotonic()+ARENA_INTERVAL
                        try:await arena.step()
                        except asyncio.CancelledError:raise
                        except Exception as exc:log.warning("Optional Arena probe delayed: %s",type(exc).__name__)
                    if queue_id==420 and LANE_BACKFILL_SECONDS and LANE_TIMELINE_PERCENT and time.monotonic()>=next_lane:
                        next_lane=time.monotonic()+LANE_BACKFILL_SECONDS
                        try:await backfill_lane(riot,routing)
                        except asyncio.CancelledError:raise
                        except Exception as exc:log.warning("Optional lane backfill delayed: %s",type(exc).__name__)
                    remaining,priority=await patch_plan(queue_id)
                    if rank_page_due(processed,queue_id,remaining,time.monotonic(),next_rank_refresh):
                        await seed_players(riot,shard);processed=0
                        next_rank_refresh=time.monotonic()+RANK_REFRESH_SECONDS
                    if not remaining:
                        if time.monotonic()-last_probe[queue_id]<900:
                            idle+=1
                            if idle>=len(rotation):await set_state("target_reached");await asyncio.sleep(30);idle=0
                            continue
                        last_probe[queue_id]=time.monotonic()
                        puuid=await next_player(force=True,queue_id=queue_id)
                        if puuid:
                            await discover_matches(riot,routing,puuid,probe=True,queue_id=queue_id)
                            await drain_pending(riot,routing,5,latest_first=True,queue_id=queue_id)
                            idle=0
                        else:
                            await seed_players(riot,shard)
                            next_rank_refresh=time.monotonic()+RANK_REFRESH_SECONDS
                        continue
                    async with SessionLocal() as db:
                        queued=await db.scalar(text("SELECT count(*) FROM collector_pending WHERE platform=:p AND queue_id=:queue"),{"p":PLATFORM,"queue":queue_id})
                    if queued:
                        await drain_pending(riot,routing,remaining,queue_id=queue_id);idle=0
                        continue
                    if queue_id==450:aram_seed_turn+=1
                    recent=queue_id==420 and ranked_recent_only(ranked_seed_turn+1,priority)
                    puuid=await next_player(priority=priority,queue_id=queue_id,prefer_aram_pool=(aram_seed_turn%5!=0),prefer_fresh_rank=recent)
                    if puuid:
                        if queue_id==420:ranked_seed_turn+=1
                        await collect_player(riot,routing,puuid,remaining,recent_only=recent,queue_id=queue_id)
                        processed+=1;idle=0
                    else:
                        idle+=1
                        if idle>=len(rotation):
                            if not await seed_players(riot,shard):await set_state("queue_wait");await asyncio.sleep(30)
                            else:await asyncio.sleep(1)
                            next_rank_refresh=time.monotonic()+RANK_REFRESH_SECONDS
                            idle=0
                except asyncio.CancelledError:raise
                except Exception as exc:
                    log.warning("Collector paused after %s",type(exc).__name__)
                    await set_state("error_wait");await asyncio.sleep(30)
    finally:
        snapshots.cancel()
        try:await snapshots
        except asyncio.CancelledError:pass


async def main():
    if deployment_errors():raise RuntimeError("Deployment blocked by Riot policy configuration")
    if demo.enabled():
        log.info("Demo mode; no Riot requests");await asyncio.Event().wait()
    if PLATFORM not in PLATFORMS:raise RuntimeError("Invalid COLLECTOR_PLATFORM")
    # Prevent duplicate collectors for the same shard across restarts/replicas.
    async with engine.connect() as lock:
        held=await lock.scalar(text("SELECT pg_try_advisory_lock(hashtext(:key))"),{"key":"scrimops:collector:"+PLATFORM})
        if not held:raise RuntimeError("Collector already running for platform")
        try:await run_worker()
        finally:await lock.execute(text("SELECT pg_advisory_unlock(hashtext(:key))"),{"key":"scrimops:collector:"+PLATFORM})


if __name__ == "__main__":
    asyncio.run(main())
