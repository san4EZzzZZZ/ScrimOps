"""Background discovery of ranked players and their recent matches.

This worker deliberately uses a conservative pace suitable for a development key.
Its queues and collected matches survive container restarts.
"""
import asyncio
import json
import logging
import os
import random
import time
from datetime import datetime, timezone
from urllib.parse import quote

import httpx
from sqlalchemy import text

from app.database import SessionLocal
from app import demo
from app.riot_policy import public_match, deployment_errors
from app.riot_erasure import is_suppressed, fingerprints, document_fingerprints, suppressed_keys
from app.lol import PLATFORMS, ensure_collector_tables, match_player_ids, normalize_match, pack_collector_match, save_players
from app.analytics_patch import normalize_patch
from app.purchase_features import sampled,parse_timeline,PARSER_VERSION
from app.riot_gate import wait_for_slot,record_retry,retry_seconds,GateBusy,GateUnavailable,observe_limits

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("collector")
TIERS = ("IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND")
DIVISIONS = ("IV", "III", "II", "I")
SEED_SOURCES = ([(tier, "IV") for tier in TIERS] +
                [(tier, None) for tier in ("MASTER", "GRANDMASTER", "CHALLENGER")] +
                [(tier, division) for division in DIVISIONS[1:] for tier in TIERS])
PLATFORM = os.getenv("COLLECTOR_PLATFORM", "ru").lower()
DELAY = max(3.0, float(os.getenv("COLLECTOR_DELAY_SECONDS", "3")))
MAX_PLAYERS = max(1,int(os.getenv("COLLECTOR_MAX_PLAYERS","5000")))
MATCH_TARGET = max(1,int(os.getenv("COLLECTOR_MATCH_TARGET","10000")))
DAILY_REQUESTS = max(1,int(os.getenv("COLLECTOR_DAILY_REQUESTS","15000")))
TIMELINE_PERCENT=max(0,min(100,int(os.getenv("COLLECTOR_TIMELINE_PERCENT","25"))))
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

async def collect_timeline(riot,routing,match_id,info):
    if info.get("queueId")!=420 or not sampled(match_id,TIMELINE_PERCENT):return
    patch=normalize_patch(info.get("gameVersion"));items=await patch_items(info.get("gameVersion"))
    if not items or not isinstance(info.get("gameStartTimestamp"),int):return
    try:
        timeline=await riot.get(routing,f"/lol/match/v5/matches/{quote(match_id,safe='')}/timeline")
        features=parse_timeline(info,timeline,items)
        if features:
            async with SessionLocal.begin() as session:
                await session.execute(text("""INSERT INTO collector_timeline_features(platform,match_id,patch,started_at,parser_version,features)
                    VALUES (:p,:id,:patch,:started,:version,CAST(:features AS jsonb)) ON CONFLICT(platform,match_id) DO UPDATE SET patch=EXCLUDED.patch,started_at=EXCLUDED.started_at,parser_version=EXCLUDED.parser_version,features=EXCLUDED.features,collected_at=now()"""),
                    {"p":PLATFORM,"id":match_id,"patch":patch,"started":info["gameStartTimestamp"],"version":PARSER_VERSION,"features":json.dumps(features,ensure_ascii=False,separators=(",",":"))})
    except (httpx.HTTPError,ValueError,TypeError,KeyError,AttributeError):
        log.warning("Optional timeline could not be processed")


def cooldown_days(empty_scans):
    return 30 if empty_scans>=5 else 7 if empty_scans>=3 else 1


async def init_policy():
    # Add scheduling columns without deleting any of the existing archive or queue.
    async with SessionLocal.begin() as session:
        await ensure_collector_tables(session)
        await session.execute(text("ALTER TABLE collector_queue ADD COLUMN IF NOT EXISTS next_check_at TIMESTAMPTZ"))
        await session.execute(text("ALTER TABLE collector_queue ADD COLUMN IF NOT EXISTS empty_scans INTEGER NOT NULL DEFAULT 0"))
        await session.execute(text("""CREATE TABLE IF NOT EXISTS collector_daily_requests (
            platform TEXT NOT NULL, utc_day DATE NOT NULL, requests INTEGER NOT NULL,
            PRIMARY KEY (platform, utc_day))"""))


async def reserve_request():
    # Includes retries and persists across restarts. Applies to this worker, not interactive API.
    async with SessionLocal.begin() as session:
        result=await session.execute(text("""INSERT INTO collector_daily_requests (platform,utc_day,requests)
            VALUES (:p,(now() AT TIME ZONE 'UTC')::date,1)
            ON CONFLICT (platform,utc_day) DO UPDATE SET requests=collector_daily_requests.requests+1
            WHERE collector_daily_requests.requests < :limit RETURNING requests"""),{"p":PLATFORM,"limit":DAILY_REQUESTS})
        return result.scalar_one_or_none() is not None


async def remaining_matches():
    async with SessionLocal.begin() as session:
        result=await session.execute(text("""SELECT count(*) FROM (
             SELECT match_id FROM collector_matches WHERE platform=:p AND collected_at>=now()-interval '30 days'
             UNION SELECT match_id FROM collector_match_archive WHERE platform=:p AND collected_at>=now()-interval '30 days'
        ) q"""),{"p":PLATFORM})
        return max(0,MATCH_TARGET-result.scalar_one())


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
        while True:
            await asyncio.sleep(max(0,self.next_request-time.monotonic()))
            try:
                await wait_for_slot(SessionLocal,max_wait=15)
            except GateBusy as exc:
                await set_state("rate_limited");await asyncio.sleep(min(60,exc.seconds));continue
            except GateUnavailable:
                log.warning("Shared Riot gate unavailable; no outbound request")
                await asyncio.sleep(30);continue
            if not await reserve_request():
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
            try:await observe_limits(SessionLocal,response.headers)
            except GateUnavailable:
                await set_state("rate_limited");await asyncio.sleep(30);continue
            if response.status_code == 429:
                delay=retry_seconds(response.headers.get("Retry-After"))
                try:await record_retry(SessionLocal,delay)
                except GateUnavailable:log.warning("Could not persist Riot cooldown")
                log.warning("Riot rate limit; waiting %s seconds", delay)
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
    async with SessionLocal.begin() as session:
        result = await session.execute(text("SELECT seed_index FROM collector_progress WHERE platform=:p"), {"p": PLATFORM})
        index = result.scalar_one()
        count=await session.scalar(text("SELECT count(*) FROM collector_queue WHERE platform=:p"),{"p":PLATFORM})
        room=max(0,MAX_PLAYERS-count)
        if not room:return False
    tier, division = SEED_SOURCES[index % len(SEED_SOURCES)]
    page = index // len(SEED_SOURCES) + 1
    await set_state("discovering_players")
    if division is None:
        data = await riot.get(shard, f"/lol/league/v4/{tier.lower()}leagues/by-queue/RANKED_SOLO_5x5")
        entries = (data or {}).get("entries", [])
    else:
        entries = await riot.get(shard, f"/lol/league/v4/entries/RANKED_SOLO_5x5/{tier}/{division}?page={page}") or []
    players = [{"platform": PLATFORM, "puuid": e["puuid"]} for e in entries if e.get("puuid")]
    blocked=await suppressed_keys(set().union(*(fingerprints(puuid=p["puuid"]) for p in players)),SessionLocal)
    players=[p for p in players if not blocked.intersection(fingerprints(puuid=p["puuid"]))]
    random.shuffle(players)
    players=players[:min(room,100)] # rotate strata rather than fill the pool from one page
    async with SessionLocal.begin() as session:
        if players:
            await session.execute(text("""
                INSERT INTO collector_queue (platform, puuid) VALUES (:platform, :puuid)
                ON CONFLICT DO NOTHING
            """), players)
        await session.execute(text("""
            UPDATE collector_progress SET seed_index=seed_index+1, pages=pages+1, last_activity=now()
            WHERE platform=:p
        """), {"p": PLATFORM})
    log.info("Seed candidates %s: %s %s, page %s", len(players), tier, division, page)
    return True


async def next_player():
    async with SessionLocal.begin() as session:
        result = await session.execute(text("""
            SELECT puuid FROM (
                SELECT puuid FROM collector_queue WHERE platform=:p
                    AND COALESCE(next_check_at, processed_at + interval '24 hours', now())<=now()
                ORDER BY processed_at ASC NULLS FIRST, added_at LIMIT 2000
            ) AS candidates ORDER BY random() LIMIT 1
        """), {"p": PLATFORM})
        return result.scalar_one_or_none()


async def collect_player(riot, routing, puuid, remaining):
    if await is_suppressed(fingerprints(puuid=puuid), SessionLocal):
        await finish_player(puuid,0)
        return remaining
    await set_state("collecting_matches")
    start = int(datetime.now(timezone.utc).timestamp()) - 30 * 86400
    ids = await riot.get(routing, f"/lol/match/v5/matches/by-puuid/{quote(puuid, safe='')}/ids?startTime={start}&queue=420&start=0&count=10")
    new_matches=0
    for match_id in ids or []:
        if not remaining:break
        async with SessionLocal.begin() as session:
            result = await session.execute(text("""
                SELECT 1 WHERE EXISTS (SELECT 1 FROM collector_matches WHERE platform=:p AND match_id=:id)
                    OR EXISTS (SELECT 1 FROM collector_match_archive WHERE platform=:p AND match_id=:id)
            """), {"p": PLATFORM, "id": match_id})
            if result.scalar_one_or_none():
                continue
        response = await riot.get(routing, f"/lol/match/v5/matches/{quote(match_id, safe='')}")
        if response is None:
            continue
        info = response["info"]
        if not public_match(info) or info.get("queueId") != 420 or await is_suppressed(document_fingerprints(info), SessionLocal):
            continue
        participants = info["participants"]
        # Each player came from this match or the ranked list; defensive fallback handles unusual Riot data.
        owner = next((p for p in participants if p.get("puuid") == puuid), None)
        if not owner:
            log.warning("Match omitted requested participant; skipping")
            continue
        normalized = normalize_match(match_id, info, puuid)
        # The analytics archive does not need display names; retain only game metrics and the IDs needed for erasure.
        for p in normalized["participants"]:
            p.pop("game_name", None); p.pop("tag_line", None)
        payload, stats = pack_collector_match(normalized)
        new=False
        async with SessionLocal.begin() as session:
            insert=await session.execute(text("""
                INSERT INTO collector_match_archive (platform, match_id, payload, stats)
                VALUES (:p, :id, :payload, CAST(:stats AS jsonb)) ON CONFLICT DO NOTHING RETURNING match_id
            """), {"p": PLATFORM, "id": match_id, "payload": payload,
                    "stats": json.dumps(stats, ensure_ascii=False, separators=(",", ":"))})
            if insert.scalar_one_or_none():
                new=True;new_matches+=1
                remaining-=1
        if new:await collect_timeline(riot,routing,match_id,info)
        # Match participants are not harvested into a searchable identity catalog.
    await finish_player(puuid,new_matches)
    return remaining


async def main():
    if deployment_errors():
        raise RuntimeError("Deployment blocked by Riot policy configuration")
    if demo.enabled():
        log.info("Demo mode; collector is paused. No Riot requests.")
        await asyncio.Event().wait()
    if PLATFORM not in PLATFORMS:
        raise RuntimeError("Invalid COLLECTOR_PLATFORM")
    await init_policy()
    key = os.getenv("RIOT_API_KEY", "").strip()
    if not key:
        await set_state("missing_key")
        log.error("RIOT_API_KEY is not configured; waiting for container restart")
        await asyncio.Event().wait()
        return
    shard, routing = PLATFORMS[PLATFORM]
    await set_state("starting")
    async with httpx.AsyncClient(timeout=15, headers={"X-Riot-Token": key}) as client:
        riot = RiotCollector(client)
        processed = 10
        while True:
            try:
                remaining=await remaining_matches()
                if not remaining:
                    await set_state("target_reached")
                    await asyncio.sleep(1800)
                    continue
                if processed >= 10:
                    await seed_players(riot, shard)
                    processed = 0
                puuid = await next_player()
                if puuid:
                    await collect_player(riot, routing, puuid, remaining)
                    processed += 1
                else:
                    if not await seed_players(riot, shard):
                        await set_state("queue_wait")
                        await asyncio.sleep(1800)
                    else:await asyncio.sleep(30)
            except (httpx.HTTPStatusError, ValueError, KeyError, TypeError) as exc:
                log.warning("Collector paused after error: %s", type(exc).__name__)
                await set_state("error_wait")
                await asyncio.sleep(60)


if __name__ == "__main__":
    asyncio.run(main())
