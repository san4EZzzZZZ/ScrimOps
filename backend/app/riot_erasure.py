"""Operator-only erasure of Riot identifiers and their stored match records.

Dry run by default. Stop API and collectors before applying to a real DB;
reapply verified requests after restoring any older backup. Never log inputs.
"""
import argparse
import asyncio
import hashlib
import json
import sys
import zlib

from fastapi import HTTPException
from sqlalchemy import text, select, delete, update, func
from sqlalchemy.exc import SQLAlchemyError
from app.database import SessionLocal, engine
from app.platform.models import RiotErasureKey, GameLink, Listing, TrainingItem


def fingerprints(puuid=None, name=None, tag=None):
    raw = []
    if isinstance(puuid, str) and puuid.strip():
        raw.append("puuid:" + puuid.strip())
    if isinstance(name, str) and name.strip() and isinstance(tag, str) and tag.strip():
        raw.append("riotid:" + name.strip().casefold() + "#" + tag.strip().casefold())
    return {hashlib.sha256(v.encode()).hexdigest() for v in raw}


def document_fingerprints(value):
    keys = set()
    if isinstance(value, dict):
        keys.update(fingerprints(value.get("puuid") or value.get("player_puuid"),
                                 value.get("game_name") or value.get("riotIdGameName") or value.get("gameName"),
                                 value.get("tag_line") or value.get("riotIdTagline") or value.get("tagLine")))
        for child in value.values():
            if isinstance(child, (dict, list)):
                keys.update(document_fingerprints(child))
    elif isinstance(value, list):
        for child in value:
            keys.update(document_fingerprints(child))
    return keys


async def suppressed_keys(keys, sessions=None):
    if not keys:
        return set()
    sessions = sessions or SessionLocal
    try:
        async with sessions() as db:
            return set((await db.scalars(select(RiotErasureKey.digest).where(RiotErasureKey.digest.in_(keys)))).all())
    except (SQLAlchemyError, OSError):
        # A failed privacy check must not allow subsequent display or storage.
        raise HTTPException(503, "Проверка приватности временно недоступна") from None


async def is_suppressed(keys,sessions=None):
    return bool(await suppressed_keys(keys,sessions))


async def require_visible(keys, sessions=None):
    if await is_suppressed(keys, sessions):
        raise HTTPException(404, "Данные недоступны")


async def erase(subject, apply=False, sessions=None):
    from app.lol import ensure_collector_tables, ensure_history, ensure_profile_cache, ensure_player_catalog
    from app.tier_store import ensure_tier_tables
    from app.arena_discovery import ensure_arena_tables
    sessions = sessions or SessionLocal
    puuid = subject.get("puuid")
    name, tag = subject.get("game_name"), subject.get("tag_line")
    keys = fingerprints(puuid, name, tag)
    if not keys or (apply and not isinstance(puuid,str)) or (apply and not puuid.strip()):
        raise ValueError("Applying requires verified PUUID; also provide known complete Riot ID")
    counts = {}
    affected = set()
    async with sessions.begin() as db:
        await ensure_collector_tables(db)
        await ensure_tier_tables(db)
        await ensure_arena_tables(db)
        await ensure_history(db)
        await ensure_profile_cache(db)
        await ensure_player_catalog(db)
        # One row at a time; compressed payloads must be decoded, not text-searched.
        for table, field, scope in (
            ("collector_matches", "data", ("platform", "match_id")),
            ("collector_match_archive", "payload", ("platform", "match_id")),
            ("player_profile_cache", "data", ("platform", "game_name", "tag_line", "match_count")),
            ("player_match_history", "matches", ("platform", "game_name", "tag_line")),
        ):
            extra = ",puuid" if table == "player_match_history" else ""
            selected = await db.stream(text(f"SELECT {','.join(scope)},{field}{extra} FROM {table}"))
            matched = []
            count = 0
            async for row in selected.mappings():
                value = json.loads(zlib.decompress(row[field])) if field == "payload" else row[field]
                own = fingerprints(row.get("puuid"), row.get("game_name"), row.get("tag_line"))
                if not keys.intersection(own | document_fingerprints(value)):
                    continue
                count += 1
                if "match_id" in row:
                    affected.add((row["platform"], row["match_id"]))
                if apply:
                    matched.append({k: row[k] for k in scope})
            await selected.close()
            if matched:
                where = " AND ".join(f"{k}=:{k}" for k in scope)
                await db.execute(text(f"DELETE FROM {table} WHERE {where}"), matched)
            counts[table] = count
        counts["collector_timeline_features"] = 0
        for platform, match_id in affected:
            params = {"p": platform, "id": match_id}
            counts["collector_timeline_features"] += int(await db.scalar(text(
                "SELECT count(*) FROM collector_timeline_features WHERE platform=:p AND match_id=:id"), params))
            if apply:
                await db.execute(text("DELETE FROM collector_timeline_features WHERE platform=:p AND match_id=:id"), params)
        if isinstance(puuid, str) and puuid:
            stmt = text("DELETE FROM collector_queue WHERE puuid=:v" if apply else "SELECT count(*) FROM collector_queue WHERE puuid=:v")
            result = await db.execute(stmt, {"v": puuid})
            counts["collector_queue"] = result.rowcount if apply else result.scalar_one()
        else:
            counts["collector_queue"] = 0
        if isinstance(puuid,str) and puuid:
            for table,column in (("collector_rank_snapshots","puuid"),("collector_pending","seed_puuid"),("collector_aram_seed","puuid"),("arena_probe_scan","puuid"),("arena_probe_pending","seed_puuid")):
                stmt=text(f"DELETE FROM {table} WHERE {column}=:v" if apply else f"SELECT count(*) FROM {table} WHERE {column}=:v")
                result=await db.execute(stmt,{"v":puuid});counts[table]=result.rowcount if apply else result.scalar_one()
        # Arena stores only anonymous placements and private erasure hashes.
        # Removing the subject invalidates the entire matched Arena observation.
        arena_where="subject_digests && CAST(:keys AS text[])"
        arena_params={"keys":list(keys)}
        if apply:
            result=await db.execute(text("DELETE FROM arena_match WHERE "+arena_where),arena_params)
            counts["arena_match"]=result.rowcount
        else:
            counts["arena_match"]=await db.scalar(text("SELECT count(*) FROM arena_match WHERE "+arena_where),arena_params)
        counts["tier_snapshot_invalidated"]=0
        # The projection rows cascade from the canonical archive. Never leave cached aggregates from erased matches.
        for platform in {p for p,_ in affected}:
            result=await db.execute(text("DELETE FROM tier_snapshot WHERE platform=:p" if apply else "SELECT count(*) FROM tier_snapshot WHERE platform=:p"),{"p":platform})
            counts["tier_snapshot_invalidated"]+=result.rowcount if apply else result.scalar_one()
            if apply:
                for p,mid in affected:
                    if p==platform:await db.execute(text("DELETE FROM collector_pending WHERE platform=:p AND match_id=:mid"),{"p":p,"mid":mid})
        links = select(GameLink)
        if puuid and name and tag:
            from sqlalchemy import or_
            links = links.where(or_(GameLink.puuid==puuid, (GameLink.name_key==name.casefold()) & (GameLink.tag_key==tag.casefold())))
        elif puuid:
            links = links.where(GameLink.puuid==puuid)
        else:
            links = links.where(GameLink.name_key==name.casefold(), GameLink.tag_key==tag.casefold())
        rows = (await db.scalars(links)).all()
        counts["game_links"] = len(rows)
        if apply:
            for row in rows:
                await db.delete(row)
        if name and tag:
            params={"n":name.casefold(),"t":tag.casefold()}
            stmt=text("DELETE FROM player_catalog WHERE lower(game_name)=:n AND lower(tag_line)=:t" if apply else
                      "SELECT count(*) FROM player_catalog WHERE lower(game_name)=:n AND lower(tag_line)=:t")
            result=await db.execute(stmt,params)
            counts["player_catalog"]=result.rowcount if apply else result.scalar_one()
            ref=(name+"#"+tag).casefold()
            listings=select(Listing).where(func.lower(Listing.riot_id)==ref)
            rows=(await db.scalars(listings)).all()
            counts["listings"]=len(rows)
            if apply:
                for row in rows:
                    row.riot_id="";row.published=False
        if apply:
            for key in keys:
                if not await db.get(RiotErasureKey,key):
                    db.add(RiotErasureKey(digest=key))
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Apply after verifying the dry run and stopping writers.")
    args = parser.parse_args()
    async def main():
        try:
            # Operator sends a JSON object via stdin from a private file, never CLI args.
            subject=json.load(sys.stdin)
            if not isinstance(subject,dict):raise ValueError("Invalid input")
            counts=await erase(subject,args.apply)
            print(json.dumps({"applied":args.apply,"counts":counts}))
        finally:
            await engine.dispose()
    asyncio.run(main())
