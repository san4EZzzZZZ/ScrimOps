"""Background discovery of ranked players and their recent matches.

This worker deliberately uses a conservative pace suitable for a development key.
Its queues and collected matches survive container restarts.
"""
import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from urllib.parse import quote

import httpx
from sqlalchemy import text

from app.database import SessionLocal
from app import demo
from app.lol import PLATFORMS, ensure_collector_tables, match_player_ids, normalize_match, pack_collector_match, save_players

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
            await asyncio.sleep(max(0, self.next_request - time.monotonic()))
            self.next_request = time.monotonic() + DELAY
            try:
                response = await self.client.get(f"https://{host}.api.riotgames.com{path}")
            except httpx.RequestError:
                await set_state("network_wait")
                await asyncio.sleep(30)
                continue
            if response.status_code == 429:
                try:
                    delay = max(1, int(response.headers.get("Retry-After", "30")))
                except ValueError:
                    delay = 30
                log.warning("Riot rate limit; waiting %s seconds", delay)
                await set_state("rate_limited")
                await asyncio.sleep(delay + 1)
                continue
            if response.status_code in (401, 403):
                log.warning("Riot key rejected; check RIOT_API_KEY and restart collector")
                await set_state("key_rejected")
                await asyncio.sleep(300)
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
    tier, division = SEED_SOURCES[index % len(SEED_SOURCES)]
    page = index // len(SEED_SOURCES) + 1
    await set_state("discovering_players")
    if division is None:
        data = await riot.get(shard, f"/lol/league/v4/{tier.lower()}leagues/by-queue/RANKED_SOLO_5x5")
        entries = (data or {}).get("entries", [])
    else:
        entries = await riot.get(shard, f"/lol/league/v4/entries/RANKED_SOLO_5x5/{tier}/{division}?page={page}") or []
    players = [{"platform": PLATFORM, "puuid": e["puuid"]} for e in entries if e.get("puuid")]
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
    log.info("Discovered %s ranked players: %s %s, page %s", len(players), tier, division, page)


async def next_player():
    async with SessionLocal.begin() as session:
        result = await session.execute(text("""
            SELECT puuid FROM (
                SELECT puuid FROM collector_queue WHERE platform=:p
                    AND (processed_at IS NULL OR processed_at < now() - interval '24 hours')
                ORDER BY processed_at ASC NULLS FIRST, added_at LIMIT 2000
            ) AS candidates ORDER BY random() LIMIT 1
        """), {"p": PLATFORM})
        return result.scalar_one_or_none()


async def collect_player(riot, routing, puuid):
    await set_state("collecting_matches")
    start = int(datetime.now(timezone.utc).timestamp()) - 30 * 86400
    ids = await riot.get(routing, f"/lol/match/v5/matches/by-puuid/{quote(puuid, safe='')}/ids?startTime={start}&queue=420&start=0&count=10")
    for match_id in ids or []:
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
        participants = info["participants"]
        # Each player came from this match or the ranked list; defensive fallback handles unusual Riot data.
        owner = next((p for p in participants if p.get("puuid") == puuid), None)
        if not owner:
            log.warning("Match omitted requested participant; skipping")
            continue
        normalized = normalize_match(match_id, info, puuid)
        payload, stats = pack_collector_match(normalized)
        discovered = [{"platform": PLATFORM, "puuid": p["puuid"]} for p in participants if p.get("puuid")]
        async with SessionLocal.begin() as session:
            await session.execute(text("""
                INSERT INTO collector_match_archive (platform, match_id, payload, stats)
                VALUES (:p, :id, :payload, CAST(:stats AS jsonb)) ON CONFLICT DO NOTHING
            """), {"p": PLATFORM, "id": match_id, "payload": payload,
                    "stats": json.dumps(stats, ensure_ascii=False, separators=(",", ":"))})
            if discovered:
                await session.execute(text("""
                    INSERT INTO collector_queue (platform, puuid) VALUES (:platform, :puuid)
                    ON CONFLICT DO NOTHING
                """), discovered)
        await save_players(match_player_ids(participants), PLATFORM)
    async with SessionLocal.begin() as session:
        await session.execute(text("UPDATE collector_queue SET processed_at=now() WHERE platform=:p AND puuid=:id"), {"p": PLATFORM, "id": puuid})
        await session.execute(text("UPDATE collector_progress SET last_activity=now() WHERE platform=:p"), {"p": PLATFORM})


async def main():
    if demo.enabled():
        log.info("Demo mode; collector is paused. No Riot requests.")
        await asyncio.Event().wait()
    if PLATFORM not in PLATFORMS:
        raise RuntimeError("Invalid COLLECTOR_PLATFORM")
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
                if processed >= 10:
                    await seed_players(riot, shard)
                    processed = 0
                puuid = await next_player()
                if puuid:
                    await collect_player(riot, routing, puuid)
                    processed += 1
                else:
                    await seed_players(riot, shard)
                    await asyncio.sleep(30)
            except (httpx.HTTPStatusError, ValueError, KeyError, TypeError) as exc:
                log.warning("Collector paused after error: %s", type(exc).__name__)
                await set_state("error_wait")
                await asyncio.sleep(60)


if __name__ == "__main__":
    asyncio.run(main())
