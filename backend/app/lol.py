"""League profile and match data from the Riot API."""
import os
import logging
import json
import math
import zlib
from datetime import datetime, timezone
from enum import Enum
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.database import SessionLocal
from app import demo
from app.riot_policy import public_match, public_record, public_profile, visible_identity
from app.riot_erasure import fingerprints, document_fingerprints, is_suppressed, require_visible

router = APIRouter(prefix="/api/v1/lol", tags=["League of Legends"])
logger = logging.getLogger(__name__)
PLATFORMS = {
    "ru": ("ru", "europe"), "euw": ("euw1", "europe"),
    "eune": ("eun1", "europe"), "tr": ("tr1", "europe"),
    "na": ("na1", "americas"), "br": ("br1", "americas"),
    "lan": ("la1", "americas"), "las": ("la2", "americas"),
    "kr": ("kr", "asia"), "jp": ("jp1", "asia"),
    "oce": ("oc1", "sea"), "sg": ("sg2", "sea"),
    "ph": ("ph2", "sea"), "tw": ("tw2", "sea"),
    "th": ("th2", "sea"), "vn": ("vn2", "sea"),
}


class Platform(str, Enum):
    ru = "ru"
    euw = "euw"
    eune = "eune"
    tr = "tr"
    na = "na"
    br = "br"
    lan = "lan"
    las = "las"
    kr = "kr"
    jp = "jp"
    oce = "oce"
    sg = "sg"
    ph = "ph"
    tw = "tw"
    th = "th"
    vn = "vn"

    @classmethod
    def _missing_(cls, value):
        if isinstance(value, str):
            normalized = value.lower()
            for member in cls:
                if member.value == normalized or PLATFORMS[member.value][0] == normalized:
                    return member
        return None


async def ensure_player_catalog(session):
    await session.execute(text("""
        CREATE TABLE IF NOT EXISTS player_catalog (
            game_name TEXT NOT NULL,
            tag_line TEXT NOT NULL,
            platform TEXT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (game_name, tag_line, platform)
        )
    """))


async def ensure_profile_cache(session):
    await session.execute(text("""
        CREATE TABLE IF NOT EXISTS player_profile_cache (
            game_name TEXT NOT NULL,
            tag_line TEXT NOT NULL,
            platform TEXT NOT NULL,
            match_count INTEGER NOT NULL,
            data JSONB NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (game_name, tag_line, platform, match_count)
        )
    """))


async def read_cached_profile(name, tag, platform, count):
    try:
        async with SessionLocal.begin() as session:
            await ensure_profile_cache(session)
            result = await session.execute(text("""
                SELECT data, updated_at FROM player_profile_cache
                WHERE game_name = :name AND tag_line = :tag
                  AND platform = :platform AND match_count = :count
            """), {"name": name.casefold(), "tag": tag.casefold(), "platform": platform, "count": count})
            row = result.mappings().first()
            if row:
                return public_profile({**row["data"], "updated_at": row["updated_at"].isoformat(), "from_cache": True})
    except (SQLAlchemyError, OSError):
        logger.exception("Не удалось прочитать сохранённый профиль")
    return None


async def save_profile_cache(name, tag, platform, count, data):
    try:
        async with SessionLocal.begin() as session:
            await ensure_profile_cache(session)
            result = await session.execute(text("""
                INSERT INTO player_profile_cache (game_name, tag_line, platform, match_count, data)
                VALUES (:name, :tag, :platform, :count, CAST(:data AS jsonb))
                ON CONFLICT (game_name, tag_line, platform, match_count)
                DO UPDATE SET data = EXCLUDED.data, updated_at = now()
                RETURNING updated_at
            """), {"name": name.casefold(), "tag": tag.casefold(), "platform": platform,
                   "count": count, "data": json.dumps(data, ensure_ascii=False)})
            return result.scalar_one().isoformat()
    except (SQLAlchemyError, OSError):
        logger.exception("Не удалось сохранить профиль")
        return None


async def save_players(players, platform):
    try:
        async with SessionLocal.begin() as session:
            await ensure_player_catalog(session)
            for name, tag in players:
                if not isinstance(name, str) or not isinstance(tag, str) or not name.strip() or not tag.strip():
                    continue
                await session.execute(text("""
                    INSERT INTO player_catalog (game_name, tag_line, platform)
                    VALUES (:name, :tag, :platform)
                    ON CONFLICT (game_name, tag_line, platform)
                    DO UPDATE SET updated_at = now()
                """), {"name": name, "tag": tag, "platform": platform})
    except (SQLAlchemyError, OSError):
        # A database outage should not prevent a Riot profile from opening.
        logger.exception("Не удалось сохранить игроков в каталог")


def match_player_ids(participants):
    """Collect only complete Riot IDs; older matches may omit these fields."""
    return {
        (name, tag)
        for player in participants
        if isinstance((name := player.get("riotIdGameName")), str)
        and isinstance((tag := player.get("riotIdTagline")), str)
        and name.strip() and tag.strip()
    }


def match_player_details(player):
    """Keep the scoreboard data returned by Match-V5 for a participant."""
    return {
        "identity_visible": visible_identity(player),
        "puuid": player.get("puuid"),
        "team_id": player.get("teamId"),
        "win": player.get("win"),
        "champion": player.get("championName"),
        "champion_id": player.get("championId"),
        "level": player.get("champLevel"),
        "kills": player.get("kills"),
        "deaths": player.get("deaths"),
        "assists": player.get("assists"),
        "cs": (player.get("totalMinionsKilled") or 0) + (player.get("neutralMinionsKilled") or 0),
        "damage": player.get("totalDamageDealtToChampions"),
        "vision": player.get("visionScore"),
        "gold": player.get("goldEarned"),
        "role": player.get("teamPosition"),
        "items": [player.get(f"item{i}") or 0 for i in range(7)],
        "summoner_spells": [player.get("summoner1Id"), player.get("summoner2Id")],
        "perks": player.get("perks"),
    }


def normalize_match(match_id, info, puuid):
    participant = next(p for p in info["participants"] if p.get("puuid") == puuid)
    return {
        "id": match_id, "champion": participant.get("championName"),
        "champion_id": participant.get("championId"), "win": participant.get("win"),
        "kills": participant.get("kills"), "deaths": participant.get("deaths"),
        "assists": participant.get("assists"),
        "cs": (participant.get("totalMinionsKilled") or 0) + (participant.get("neutralMinionsKilled") or 0),
        "damage": participant.get("totalDamageDealtToChampions"), "vision": participant.get("visionScore"),
        "gold": participant.get("goldEarned"), "role": participant.get("teamPosition"),
        "queue_id": info.get("queueId"), "duration_seconds": info.get("gameDuration"),
        "started_at": info.get("gameStartTimestamp"), "player_puuid": puuid,
        "participants": [match_player_details(p) for p in info["participants"]],
        "bans": [ban.get("championId") for team in info.get("teams", []) for ban in team.get("bans", []) if ban.get("championId", -1) > 0] if "teams" in info else None,
        "game_version": info.get("gameVersion"), "game_type": info.get("gameType", "MATCHED_GAME"),
    }


TIER_MIN_GAMES=100

def calculate_tiers(matches, role="ALL"):
    """Summarize and conservatively rank champion/role observations."""
    stats = {}
    role_matches = {}
    banned = {}
    ban_observed = 0
    for match in matches:
        if isinstance(match.get("bans"), list):
            ban_observed += 1
            for champion_id in set(match["bans"]):
                banned[champion_id] = banned.get(champion_id, 0) + 1
        seen_roles = set()
        for player in match.get("participants", []):
            position = player.get("role")
            champion = player.get("champion")
            if position not in {"TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"} or not champion:
                continue
            if role != "ALL" and position != role:
                continue
            if not isinstance(player.get("win"), bool):
                continue
            key = (player.get("champion_id"), champion, position)
            entry = stats.setdefault(key, {"champion_id": key[0], "champion": champion,
                                           "role": position, "games": 0, "wins": 0})
            entry["games"] += 1
            entry["wins"] += int(player["win"])
            seen_roles.add(position)
        for position in seen_roles:
            role_matches[position] = role_matches.get(position, 0) + 1
    results = []
    for entry in stats.values():
        n, wins = entry["games"], entry["wins"]
        p, z = wins / n, 1.96
        lower = max(0.0, (p + z*z/(2*n) - z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))) / (1+z*z/n)) * 100
        pick_rate = n * 100 / role_matches[entry["role"]]
        ban_rate = banned.get(entry["champion_id"], 0) * 100 / ban_observed if ban_observed else None
        # An experimental score, not a reproduction of U.GG's methodology.
        score = lower + min(pick_rate, 20) * .05
        if ban_rate is not None and ban_observed >= len(matches) * .8:
            score += min(ban_rate, 50) * .02
        results.append({**entry, "win_rate": round(p*100, 1), "pick_rate": round(pick_rate, 1),
                        "ban_rate": round(ban_rate, 1) if ban_rate is not None else None,
                        "confidence_low": round(lower, 1), "sample_status":"small" if n<TIER_MIN_GAMES else "provisional" if n<400 else "larger", "score": round(score, 2), "tier": None})
    for position in {entry["role"] for entry in results}:
        eligible = sorted((e for e in results if e["role"] == position and e["games"] >= TIER_MIN_GAMES),
                          key=lambda e: (-e["score"], -e["games"], e["champion"]))
        if len(eligible) < 10:
            continue
        for index, entry in enumerate(eligible):
            percentile = (index + .5) / len(eligible)
            entry["tier"] = "S" if percentile <= .1 else "A" if percentile <= .3 else "B" if percentile <= .7 else "C" if percentile <= .9 else "D"
    return sorted(results, key=lambda x: (x["tier"] is None, -x["score"], -x["games"], x["champion"]))


from app.analytics_patch import choose_patch,normalize_patch,sql_patch

PATCH_PATTERN="^(auto|unknown|DEMO|[0-9]{1,4}[.][0-9]{1,4})$"

@router.get("/champions/tiers")
async def champion_tiers(platform: Platform=Platform.ru,
                         role:str=Query("ALL",pattern="^(ALL|TOP|JUNGLE|MIDDLE|BOTTOM|UTILITY)$"),
                         patch:str=Query("auto",pattern=PATCH_PATTERN),
                         rank:str=Query("ALL",pattern="^(ALL|IRON|BRONZE|SILVER|GOLD|PLATINUM|EMERALD|DIAMOND|MASTER|GRANDMASTER|CHALLENGER|EMERALD_PLUS|DIAMOND_PLUS|MASTER_PLUS)$"),
                         mode:str=Query("ranked",pattern="^(ranked|aram|aram_mayhem)$")):
    from app.tier_engine import demo_tier_rows,score_rows,MIN_GAMES,MODES
    from app.tier_store import read_tiers
    queue_id=MODES[mode]
    if queue_id!=420 and (role!="ALL" or rank!="ALL"):
        raise HTTPException(422,"Ранги и позиции доступны только для рейтинговой очереди")
    scope={"mode":mode,"queue_id":queue_id,"rank":rank,"role":role,"platform":platform.value}
    if demo.enabled():
        rows=demo_tier_rows(rank,queue_id) if platform.value=="ru" and patch in ("auto","DEMO") else []
        return {**scope,"patch":"DEMO" if patch in ("auto","DEMO") else patch,
                "available_patches":["DEMO"] if platform.value=="ru" else [],"source":"demo","synthetic":True,
                "matches_analyzed":sum(r["games"] for r in rows)//10,"min_games":MIN_GAMES,
                "observations":sum(r["games"] for r in rows if role=="ALL" or r["role"]==role),"tiers":score_rows(rows,role),"updated_at":None}
    if queue_id==2400:
        # Riot does not expose this mode through the authorized public Match-V5 API.
        # Do not publish even a pre-existing archive/snapshot as current live data.
        return {**scope,"queue":"ARAM_MAYHEM","patch":"unknown" if patch=="auto" else patch,
                "available_patches":[],"source":"riot_unavailable","synthetic":False,
                "matches_analyzed":0,"min_games":MIN_GAMES,"observations":0,"tiers":[],"updated_at":None}
    try:
        async with SessionLocal() as session:
            data=await read_tiers(session,platform.value,patch,rank,role,queue_id)
        return {**data,**scope,"queue":{420:"RANKED_SOLO_5x5",450:"ARAM",2400:"ARAM_MAYHEM"}[queue_id],"source":"stored_matches","synthetic":False}
    except (SQLAlchemyError,OSError):
        logger.exception("Не удалось прочитать тир-лист")
        raise HTTPException(503,"Тир-лист временно недоступен") from None


async def ensure_collector_tables(session):
    await session.execute(text("""
        CREATE TABLE IF NOT EXISTS collector_queue (
            platform TEXT NOT NULL, puuid TEXT NOT NULL,
            processed_at TIMESTAMPTZ, added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (platform, puuid)
        )
    """))
    await session.execute(text("""
        CREATE TABLE IF NOT EXISTS collector_matches (
            platform TEXT NOT NULL, match_id TEXT NOT NULL, data JSONB NOT NULL,
            collected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (platform, match_id)
        )
    """))
    await session.execute(text("""
        CREATE TABLE IF NOT EXISTS collector_match_archive (
            platform TEXT NOT NULL, match_id TEXT NOT NULL,
            payload BYTEA NOT NULL, stats JSONB NOT NULL,
            collected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (platform, match_id)
        )
    """))
    await session.execute(text("""
        CREATE TABLE IF NOT EXISTS collector_progress (
            platform TEXT PRIMARY KEY, seed_index INTEGER NOT NULL DEFAULT 0,
            pages INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'starting',
            last_activity TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """))

    await session.execute(text("""CREATE TABLE IF NOT EXISTS collector_timeline_features (
        platform TEXT NOT NULL, match_id TEXT NOT NULL, patch TEXT NOT NULL,
        started_at BIGINT NOT NULL, parser_version INTEGER NOT NULL, features JSONB NOT NULL,
        collected_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(platform,match_id))"""))
    await session.execute(text("CREATE INDEX IF NOT EXISTS ix_collector_timeline_patch ON collector_timeline_features(platform,patch,started_at)"))


def pack_collector_match(match):
    """Store full data losslessly; keep only the small fields required for statistics."""
    payload = zlib.compress(json.dumps(match, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9)
    stats = {key: match.get(key) for key in ("id", "queue_id", "duration_seconds", "started_at", "bans", "game_version")}
    stats["participants"] = [
        {key: player.get(key) for key in ("champion_id", "champion", "role", "win")}
        for player in match.get("participants", [])
    ]
    return payload, stats


@router.get("/collector/status")
async def collector_status(platform: Platform = Platform.ru):
    if demo.enabled():
        return {"state":"demo","matches":5 if platform.value=="ru" else 0,"players":3 if platform.value=="ru" else 0,"processed":0,"source":"demo"}
    try:
        async with SessionLocal.begin() as session:
            await ensure_collector_tables(session)
            from app.tier_store import ensure_aram_seed_table,collector_coverage
            await ensure_aram_seed_table(session)
            from app.arena_discovery import ensure_arena_tables
            await ensure_arena_tables(session)
            result = await session.execute(text("""
                SELECT (SELECT count(*) FROM (SELECT match_id FROM collector_matches WHERE platform=:platform
                    UNION SELECT match_id FROM collector_match_archive WHERE platform=:platform) ids) AS matches,
                    (SELECT count(*) FROM collector_queue WHERE platform=:platform) AS players,
                    (SELECT count(*) FROM collector_queue WHERE platform=:platform AND processed_at IS NOT NULL) AS processed,
                    (SELECT count(*) FROM collector_aram_seed WHERE platform=:platform) AS aram_seed_players,
                    (SELECT count(*) FROM collector_aram_seed WHERE platform=:platform AND last_discovery_at IS NOT NULL) AS aram_seed_processed,
                    (SELECT count(*) FROM arena_match WHERE platform=:platform) AS arena_matches,
                    (SELECT count(*) FROM arena_probe_pending WHERE platform=:platform) AS arena_pending,
                    (SELECT scans FROM arena_probe_state WHERE platform=:platform) AS arena_scans,
                    (SELECT state FROM arena_probe_state WHERE platform=:platform) AS arena_state,
                    (SELECT http_status FROM arena_probe_state WHERE platform=:platform) AS arena_http_status,
                    (SELECT state FROM collector_progress WHERE platform=:platform) AS state,
                    (SELECT last_activity FROM collector_progress WHERE platform=:platform) AS last_activity
            """), {"platform": platform.value})
            from app.riot_gate import pace_diagnostics
            return {**dict(result.mappings().one()),"coverage":await collector_coverage(session,platform.value),
                    "riot_pacing":await pace_diagnostics(session,platform.value)}
    except (SQLAlchemyError, OSError):
        raise HTTPException(503, "Статус сборщика недоступен") from None


@router.get("/players/suggestions")
async def player_suggestions(q: str = Query(min_length=2, max_length=64), platform: Platform = Platform.ru):
    query = q.strip()
    if demo.enabled():
        return demo.suggestions(query,platform.value) if len(query)>=2 else []
    return []  # Real profiles are resolved only by an explicitly entered Riot ID.

async def riot_get(client, host, path):
    from app.riot_gate import wait_for_slot,record_retry,GateBusy,GateUnavailable,retry_seconds,observe_limits,method_label
    method=method_label(path)
    try:
        await wait_for_slot(SessionLocal,host=host,method=method)
    except GateBusy as exc:
        raise HTTPException(429,"Локальная очередь запросов Riot занята",headers={"Retry-After":str(exc.seconds)}) from None
    except GateUnavailable:
        raise HTTPException(503,"Контроль лимитов Riot недоступен; запрос не отправлен") from None
    try:
        response = await client.get(f"https://{host}.api.riotgames.com{path}")
    except httpx.RequestError:
        raise HTTPException(502, "Не удалось связаться с Riot API") from None
    try:await observe_limits(SessionLocal,response.headers,host=host,method=method,status=response.status_code)
    except GateUnavailable:raise HTTPException(503,"Контроль лимитов Riot недоступен") from None
    if response.status_code == 404:
        raise HTTPException(404, "Данные игрока не найдены на выбранном сервере")
    if response.status_code in (401, 403):
        try:await record_retry(SessionLocal,300)
        except GateUnavailable:pass
        raise HTTPException(502, "Riot API отклонил ключ: проверьте RIOT_API_KEY")
    if response.status_code == 429:
        seconds=retry_seconds(response.headers.get("Retry-After"))
        try:await record_retry(SessionLocal,seconds,host=host)
        except GateUnavailable:logger.warning("Could not persist Riot cooldown")
        raise HTTPException(429,"Превышен лимит запросов Riot API",headers={"Retry-After":str(seconds)})
    if not response.is_success:
        raise HTTPException(502, "Riot API вернул ошибку")
    try:
        return response.json()
    except ValueError:
        raise HTTPException(502, "Riot API вернул некорректные данные") from None


async def ensure_history(session):
    await session.execute(text("""
        CREATE TABLE IF NOT EXISTS player_match_history (
            game_name TEXT NOT NULL, tag_line TEXT NOT NULL, platform TEXT NOT NULL,
            puuid TEXT NOT NULL, cutoff BIGINT NOT NULL, next_offset INTEGER NOT NULL DEFAULT 0,
            complete BOOLEAN NOT NULL DEFAULT FALSE, matches JSONB NOT NULL DEFAULT '[]'::jsonb,
            PRIMARY KEY (game_name, tag_line, platform)
        )
    """))


async def restart_history(name, tag, platform):
    try:
        async with SessionLocal.begin() as session:
            await ensure_history(session)
            await session.execute(text("""
                UPDATE player_match_history SET cutoff=:cutoff, next_offset=0, complete=false
                WHERE game_name=:name AND tag_line=:tag AND platform=:platform
            """), {"name": name.casefold(), "tag": tag.casefold(), "platform": platform,
                    "cutoff": int(datetime.now(timezone.utc).timestamp())})
    except (SQLAlchemyError, OSError):
        logger.exception("Не удалось продолжить обновление истории")


HISTORY_DAYS=30
HISTORY_MAX_MATCHES=200


def history_response(row):
    cutoff=row["cutoff"]
    low=(cutoff-HISTORY_DAYS*86400)*1000
    high=cutoff*1000+999
    records=[m for m in public_profile({"matches":row["matches"]})["matches"] if isinstance(m.get("started_at"),int) and low<=m["started_at"]<=high]
    # Existing historical archives are retained; only the response and future collection are bounded.
    unique={m["id"]:m for m in records if m.get("id")}
    matches=sorted(unique.values(),key=lambda m:m["started_at"],reverse=True)[:HISTORY_MAX_MATCHES]
    limited=row["next_offset"]>=HISTORY_MAX_MATCHES
    return {"matches":matches,"complete":bool(row["complete"] or limited),"limited":limited,"window_days":HISTORY_DAYS,"max_matches":HISTORY_MAX_MATCHES,"cutoff":cutoff}


@router.post("/players/{game_name}/{tag_line}/history")
async def load_history(game_name: str, tag_line: str, platform: Platform = Platform.ru):
    """Load and persist a small batch, using a fixed cutoff to keep offsets stable."""
    if demo.enabled():
        return {"matches":demo.matches(demo.player(game_name,tag_line,platform.value)),"complete":True,"source":"demo"}
    await require_visible(fingerprints(name=game_name,tag=tag_line), SessionLocal)
    key = os.getenv("RIOT_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "RIOT_API_KEY не задан в .env")
    shard, routing = PLATFORMS[platform.value]
    params = {"name": game_name.casefold(), "tag": tag_line.casefold(), "platform": platform.value}
    try:
        async with SessionLocal.begin() as session:
            await ensure_history(session)
            result = await session.execute(text("""
                SELECT puuid, cutoff, next_offset, complete, matches FROM player_match_history
                WHERE game_name=:name AND tag_line=:tag AND platform=:platform
            """), params)
            row = result.mappings().first()
        async with httpx.AsyncClient(timeout=10, headers={"X-Riot-Token": key}) as client:
            account = await riot_get(client, "europe" if routing == "sea" else routing,
                f"/riot/account/v1/accounts/by-riot-id/{quote(game_name, safe='')}/{quote(tag_line, safe='')}")
            await require_visible(document_fingerprints(account), SessionLocal)
            puuid = account["puuid"]
            if not row or row["puuid"] != puuid:
                # Confirm that this is a League account on the chosen platform.
                await riot_get(client, shard, f"/lol/summoner/v4/summoners/by-puuid/{quote(puuid, safe='')}")
                async with SessionLocal.begin() as session:
                    await session.execute(text("""
                        INSERT INTO player_match_history (game_name, tag_line, platform, puuid, cutoff)
                        VALUES (:name, :tag, :platform, :puuid, :cutoff)
                        ON CONFLICT (game_name,tag_line,platform) DO UPDATE SET puuid=EXCLUDED.puuid,
                            cutoff=EXCLUDED.cutoff,next_offset=0,complete=false,matches='[]'::jsonb
                        WHERE player_match_history.puuid<>EXCLUDED.puuid
                    """), {**params, "puuid": puuid, "cutoff": int(datetime.now(timezone.utc).timestamp())})
                    result = await session.execute(text("""
                        SELECT puuid, cutoff, next_offset, complete, matches FROM player_match_history
                        WHERE game_name=:name AND tag_line=:tag AND platform=:platform
                    """), params)
                    row = result.mappings().one()
            if row["complete"] or row["next_offset"]>=HISTORY_MAX_MATCHES:
                return history_response(row)
            puuid, offset, cutoff = row["puuid"], row["next_offset"], row["cutoff"]
            await require_visible(fingerprints(puuid=puuid), SessionLocal)
            known = {m["id"]: m for m in row["matches"]}
            batch=min(5,HISTORY_MAX_MATCHES-offset)
            ids = await riot_get(client, routing,
                f"/lol/match/v5/matches/by-puuid/{quote(puuid, safe='')}/ids?start={offset}&count={batch}&startTime={cutoff-HISTORY_DAYS*86400}&endTime={cutoff}")
            for match_id in ids[:batch]:
                normalized = known.get(match_id)
                if normalized is None:
                    match = await riot_get(client, routing, f"/lol/match/v5/matches/{quote(match_id, safe='')}")
                    info = match["info"]
                    owner = next((p for p in info.get("participants", []) if p.get("puuid") == puuid), {})
                    if public_match(info) and visible_identity(owner) and not await is_suppressed(document_fingerprints(info), SessionLocal):
                        normalized = normalize_match(match_id, info, puuid)
                if normalized is not None and not public_record(normalized):
                    normalized = None
                # A private/unsupported match still advances the upstream cursor; no data is stored.
                batch_data = [normalized] if normalized is not None else []
                # Atomic cursor advancement prevents duplicates if two tabs load the same batch.
                async with SessionLocal.begin() as session:
                    result = await session.execute(text("""
                        UPDATE player_match_history SET matches = CASE WHEN matches @> CAST(:needle AS jsonb)
                            THEN matches ELSE matches || CAST(:match AS jsonb) END,
                            next_offset = next_offset + 1
                        WHERE game_name=:name AND tag_line=:tag AND platform=:platform AND next_offset=:offset AND cutoff=:cutoff
                    """), {**params, "offset": offset, "cutoff": cutoff, "match": json.dumps(batch_data, ensure_ascii=False),
                            "needle": json.dumps([{"id": match_id}])})
                    if result.rowcount != 1:
                        break
                offset += 1
            if len(ids) < batch or offset>=HISTORY_MAX_MATCHES:
                async with SessionLocal.begin() as session:
                    await session.execute(text("""
                        UPDATE player_match_history SET complete=true
                        WHERE game_name=:name AND tag_line=:tag AND platform=:platform AND next_offset=:offset AND cutoff=:cutoff
                    """), {**params, "offset": offset, "cutoff": cutoff})
            async with SessionLocal.begin() as session:
                result = await session.execute(text("""
                    SELECT matches, complete, cutoff, next_offset FROM player_match_history
                    WHERE game_name=:name AND tag_line=:tag AND platform=:platform
                """), params)
                current = result.mappings().one()
                return history_response(current)
    except (SQLAlchemyError, OSError):
        logger.exception("Не удалось загрузить историю матчей")
        raise HTTPException(503, "База истории матчей недоступна") from None
    except (KeyError, TypeError, StopIteration):
        raise HTTPException(502, "Riot API вернул некорректные данные матча") from None


@router.get("/players/{game_name}/{tag_line}")
async def player_profile(game_name: str, tag_line: str, platform: Platform = Platform.ru, count: int = Query(5, ge=1, le=10), refresh: bool = False):
    if demo.enabled():
        return demo.profile(game_name,tag_line,platform.value,count)
    await require_visible(fingerprints(name=game_name,tag=tag_line), SessionLocal)
    key = os.getenv("RIOT_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "RIOT_API_KEY не задан в .env")
    shard, routing = PLATFORMS[platform.value]
    async with httpx.AsyncClient(timeout=10, headers={"X-Riot-Token": key}) as client:
        account = await riot_get(client, "europe" if routing == "sea" else routing,
            f"/riot/account/v1/accounts/by-riot-id/{quote(game_name, safe='')}/{quote(tag_line, safe='')}")
        try:
            await require_visible(document_fingerprints(account), SessionLocal)
            if not refresh:
                cached = await read_cached_profile(game_name, tag_line, platform.value, count)
                if cached and cached.get("puuid")==account["puuid"]:
                    return {**cached,"game_name":account.get("gameName"),"tag_line":account.get("tagLine")}
            puuid = quote(account["puuid"], safe="")
            summoner = await riot_get(client, shard, f"/lol/summoner/v4/summoners/by-puuid/{puuid}")
            ranks = await riot_get(client, shard, f"/lol/league/v4/entries/by-puuid/{puuid}")
            ids = await riot_get(client, routing, f"/lol/match/v5/matches/by-puuid/{puuid}/ids?start=0&count={count}")
            matches = []
            await save_players({(account.get("gameName"), account.get("tagLine"))}, platform.value)
            for match_id in ids:
                match = await riot_get(client, routing, f"/lol/match/v5/matches/{quote(match_id, safe='')}")
                info = match["info"]
                owner = next((p for p in info.get("participants", []) if p.get("puuid") == account["puuid"]), {})
                if not public_match(info) or not visible_identity(owner) or await is_suppressed(document_fingerprints(info), SessionLocal):
                    continue
                matches.append(normalize_match(match_id, info, account["puuid"]))
            profile = {"puuid":account["puuid"], "game_name": account.get("gameName"), "tag_line": account.get("tagLine"),
                    "platform": platform.value, "summoner_level": summoner.get("summonerLevel"),
                    "profile_icon_id": summoner.get("profileIconId"), "ranks": [{k:r.get(k) for k in ("queueType","tier","rank","leaguePoints","wins","losses","hotStreak","veteran","freshBlood","inactive")} for r in ranks if isinstance(r,dict)], "matches": matches}
            updated_at = await save_profile_cache(game_name, tag_line, platform.value, count, profile)
            if refresh:
                await restart_history(game_name, tag_line, platform.value)
            return {**public_profile(profile), "updated_at": updated_at or datetime.now(timezone.utc).isoformat(),
                    "from_cache": False, "cache_saved": updated_at is not None}
        except (KeyError, TypeError, StopIteration):
            raise HTTPException(502, "Riot API вернул некорректные данные") from None


@router.get("/matches/{match_id}/timeline")
async def match_timeline(match_id: str, platform: Platform=Platform.ru,
                         player_puuid: str|None=Query(None,max_length=128)):
    """Public match timeline. Never fabricates data or exposes private custom-match events."""
    import re
    from app.analytics import make_timeline
    if demo.enabled():
        return demo.timeline(match_id,player_puuid,platform.value)
    shard,routing=PLATFORMS[platform.value]
    if not re.fullmatch(re.escape(shard.upper())+r"_[0-9]{1,20}",match_id):
        raise HTTPException(422,"Некорректный ID матча для выбранного сервера")
    key=os.getenv("RIOT_API_KEY","").strip()
    if not key:raise HTTPException(503,"RIOT_API_KEY не задан в .env")
    base=f"/lol/match/v5/matches/{quote(match_id,safe='')}"
    async with httpx.AsyncClient(timeout=10,headers={"X-Riot-Token":key}) as client:
        match=await riot_get(client,routing,base)
        info=match.get("info",{}) if isinstance(match,dict) else {}
        # Restrict to public queues used by this MVP. Custom/private and other modes require separate authorization.
        if not public_match(info):
            raise HTTPException(403,"Таймлайн доступен только для поддерживаемых публичных очередей")
        await require_visible(document_fingerprints(info), SessionLocal)
        participants=info.get("participants",[])
        if not isinstance(participants,list):
            raise HTTPException(502,"Riot вернул некорректный состав")
        participants=[p for p in participants if isinstance(p,dict)]
        if player_puuid and not any(p.get("puuid")==player_puuid and visible_identity(p) for p in participants):
            raise HTTPException(404,"Игрок не найден в этом матче")
        timeline=await riot_get(client,routing,base+"/timeline")
        frames=timeline.get("info",{}).get("frames",[]) if isinstance(timeline,dict) else []
        if not isinstance(frames,list):raise HTTPException(502,"Riot вернул некорректную временную шкалу")
        return make_timeline(match_id,participants,[f for f in frames if isinstance(f,dict)],player_puuid,"riot")


@router.get("/champions/builds")
async def champion_builds(champion: str=Query(min_length=1,max_length=40),
                          platform: Platform=Platform.ru,
                          role: str=Query("ALL",pattern="^(ALL|TOP|JUNGLE|MIDDLE|BOTTOM|UTILITY)$"),patch:str=Query("auto",pattern=PATCH_PATTERN),opponent:str=Query("",max_length=40),rank:str=Query("ALL",pattern="^(ALL|IRON|BRONZE|SILVER|GOLD|PLATINUM|EMERALD|DIAMOND|MASTER|GRANDMASTER|CHALLENGER|EMERALD_PLUS|DIAMOND_PLUS|MASTER_PLUS)$")):
    from app.builds import summarize,unpack_archive,matchup_timelines
    from app.purchase_features import aggregate_features,PARSER_VERSION
    from app.tier_store import indexed_build_matches,champion_lane_stats
    from app.tier_engine import rank_members,RANKS
    champion=champion.strip();opponent=opponent.strip()
    if not champion:raise HTTPException(422,"Укажите чемпиона")
    if demo.enabled():
        matches=demo.matches(demo.player("Raven","RU1")) if platform.value=="ru" else []
        selected,available=choose_patch((m.get("game_version") for m in matches),patch)
        matches=[m for m in matches if normalize_patch(m.get("game_version"))==selected]
        # Fictional rank labels are stable in demo only; never used for live classification.
        import hashlib
        eligible_slots=None if rank=="ALL" else {
            m["id"]:{i for i,_ in enumerate(m.get("participants",[])) if RANKS[int(hashlib.sha256((m["id"]+":"+str(i)).encode()).hexdigest()[:8],16)%len(RANKS)] in rank_members(rank)}
            for m in matches}
        # Fictional timeline observations, explicitly separate from the final inventory.
        features=[(m["id"],[{"champion":p.get("champion"),"role":p.get("role"),"win":p.get("win"),"starter":[1056,2003,2003],"completed":[6655,3020,4645,3157,3165],"skills":[1,3,2,1,1,4]} for i,p in enumerate(m.get("participants",[])) if eligible_slots is None or i in eligible_slots[m["id"]]]) for m in matches if m.get("queue_id")==420]
        return {"champion":champion,"platform":platform.value,"role":role,"rank":rank,"opponent":opponent,"source":"demo","patch":selected,"available_patches":available,
                **summarize(matches,champion,role,opponent,eligible_slots),"timeline":aggregate_features(matchup_timelines(matches,features,champion,role,opponent),champion,role)}
    params={"p":platform.value,"champion":champion,"role":role,
            "since":int((datetime.now(timezone.utc).timestamp()-30*86400)*1000)}
    try:
        async with SessionLocal.begin() as session:
            await ensure_history(session);await ensure_profile_cache(session);await ensure_collector_tables(session)
            # Once the worker has projected archives, use exactly the same scope as tier lists.
            has_projection=await session.scalar(text("SELECT to_regclass('tier_match') IS NOT NULL"))
            if has_projection:
                selected,available,selected_matches,slots,features=await indexed_build_matches(session,platform.value,patch,rank,champion,role)
                if available or rank!="ALL":
                    return {"champion":champion,"platform":platform.value,"role":role,"rank":rank,"opponent":opponent,
                            "source":"stored_matches","patch":selected,"available_patches":available,
                            "lane":await champion_lane_stats(session,platform.value,selected,rank,champion,role,opponent),
                            **summarize(selected_matches,champion,role,opponent,slots),
                            "timeline":aggregate_features(matchup_timelines(selected_matches,features,champion,role,opponent),champion,role)}
            if rank!="ALL":
                return {"champion":champion,"platform":platform.value,"role":role,"rank":rank,"opponent":opponent,
                        "source":"stored_matches","patch":patch if patch!="auto" else "unknown","available_patches":[],
                        **summarize([],champion,role,opponent),"timeline":aggregate_features([],champion,role)}
            versions=await session.execute(text("""WITH samples AS (
              SELECT m AS match FROM player_match_history h CROSS JOIN LATERAL jsonb_array_elements(h.matches) m WHERE h.platform=:p
              UNION ALL SELECT m AS match FROM player_profile_cache c CROSS JOIN LATERAL jsonb_array_elements(c.data->'matches') m WHERE c.platform=:p
              UNION ALL SELECT c.data AS match FROM collector_matches c WHERE c.platform=:p
              UNION ALL SELECT c.stats AS match FROM collector_match_archive c WHERE c.platform=:p
            ) SELECT DISTINCT match->>'game_version' FROM samples WHERE match->>'queue_id'='420'
             AND (match->>'started_at') ~ '^[0-9]+$' AND (match->>'started_at')::bigint>=:since"""),params)
            selected,available=choose_patch((row[0] for row in versions),patch);params["patch"]=selected
            raw=await session.execute(text(f"""
                WITH all_matches AS (
                    SELECT m AS match FROM player_match_history h
                    CROSS JOIN LATERAL jsonb_array_elements(h.matches) m WHERE h.platform=:p
                    UNION ALL
                    SELECT m AS match FROM player_profile_cache c
                    CROSS JOIN LATERAL jsonb_array_elements(c.data->'matches') m WHERE c.platform=:p
                    UNION ALL
                    SELECT c.data AS match FROM collector_matches c WHERE c.platform=:p
                ), chosen AS (
                    SELECT DISTINCT ON (match->>'id') match FROM all_matches
                    WHERE match->>'id' IS NOT NULL AND match->>'queue_id'='420'
                    AND (match->>'started_at') ~ '^[0-9]+$'
                    AND (match->>'started_at')::bigint >= :since
                    AND {sql_patch('match')} = :patch
                    AND EXISTS (SELECT 1 FROM jsonb_array_elements(CASE
                      WHEN jsonb_typeof(match->'participants')='array' THEN match->'participants' ELSE '[]'::jsonb END) v
                      WHERE lower(v->>'champion')=lower(:champion) AND (:role='ALL' OR v->>'role'=:role))
                    ORDER BY match->>'id'
                )
                SELECT match FROM chosen ORDER BY (match->>'started_at')::bigint DESC LIMIT 300
            """),params)
            matches=[row[0] for row in raw]
            archived=await session.execute(text(f"""
                SELECT payload FROM collector_match_archive WHERE platform=:p
                AND stats->>'queue_id'='420' AND (stats->>'started_at') ~ '^[0-9]+$'
                AND (stats->>'started_at')::bigint >= :since
                AND {sql_patch('stats')} = :patch
                AND EXISTS (SELECT 1 FROM jsonb_array_elements(CASE
                   WHEN jsonb_typeof(stats->'participants')='array' THEN stats->'participants' ELSE '[]'::jsonb END) v
                   WHERE lower(v->>'champion')=lower(:champion) AND (:role='ALL' OR v->>'role'=:role))
                ORDER BY (stats->>'started_at')::bigint DESC LIMIT 300
            """),params)
            archive_matches=[unpack_archive(bytes(row[0])) for row in archived]
            extracted=await session.execute(text("""SELECT match_id,features FROM collector_timeline_features WHERE platform=:p AND patch=:patch AND started_at>=:since AND parser_version=:version
                AND EXISTS (SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(features)='array' THEN features ELSE '[]'::jsonb END) v WHERE lower(v->>'champion')=lower(:champion) AND (:role='ALL' OR v->>'role'=:role))
                ORDER BY started_at DESC LIMIT 1000"""),{**params,"version":PARSER_VERSION})
            all_matches=[m for m in archive_matches if m]+matches
            timeline_stats=aggregate_features(matchup_timelines(all_matches,[(row[0],row[1]) for row in extracted],champion,role,opponent),champion,role)
        # Prefer full archived payloads; then fill from cache and history. De-duplicate by match ID.
        return {"champion":champion,"platform":platform.value,"role":role,"rank":rank,"opponent":opponent,"source":"stored_matches","patch":selected,"available_patches":available,
                **summarize(all_matches,champion,role,opponent),"timeline":timeline_stats}
    except (SQLAlchemyError,OSError):
        logger.exception("Не удалось получить наборы предметов")
        raise HTTPException(503,"Статистика сборок недоступна: проверьте базу") from None
