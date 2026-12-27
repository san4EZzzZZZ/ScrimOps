"""Move legacy collector data into a lossless compressed archive in small transactions."""
import argparse
import asyncio
import json
import zlib
from sqlalchemy import text
from app.database import SessionLocal
from app.lol import ensure_collector_tables, pack_collector_match, calculate_tiers


async def migrate_batch(dry_run=False, batch_size=100):
    async with SessionLocal() as session:
        async with session.begin():
            await ensure_collector_tables(session)
            result = await session.execute(text("""
                SELECT platform, match_id, data, collected_at FROM collector_matches
                ORDER BY platform, match_id LIMIT :limit FOR UPDATE SKIP LOCKED
            """), {"limit": batch_size})
            rows = result.mappings().all()
            for row in rows:
                original = row["data"]
                payload, stats = pack_collector_match(original)
                if json.loads(zlib.decompress(payload)) != original:
                    raise ValueError("Compression round-trip verification failed")
                if calculate_tiers([original]) != calculate_tiers([stats]):
                    raise ValueError("Statistical projection verification failed")
                result = await session.execute(text("""
                    INSERT INTO collector_match_archive (platform, match_id, payload, stats, collected_at)
                    VALUES (:platform, :id, :payload, CAST(:stats AS jsonb), :collected_at)
                    ON CONFLICT DO NOTHING RETURNING match_id
                """), {"platform": row["platform"], "id": row["match_id"], "payload": payload,
                        "stats": json.dumps(stats, ensure_ascii=False, separators=(",", ":")),
                        "collected_at": row["collected_at"]})
                if result.scalar_one_or_none() is None:
                    existing = await session.execute(text("""
                        SELECT payload FROM collector_match_archive WHERE platform=:p AND match_id=:id
                    """), {"p": row["platform"], "id": row["match_id"]})
                    if json.loads(zlib.decompress(existing.scalar_one())) != original:
                        raise ValueError("Existing archive differs from legacy data; migration stopped")
                await session.execute(text("""
                    DELETE FROM collector_matches WHERE platform=:p AND match_id=:id
                """), {"p": row["platform"], "id": row["match_id"]})
            if dry_run:
                await session.rollback()
            return len(rows)


async def main(dry_run):
    total = 0
    while True:
        count = await migrate_batch(dry_run)
        total += count
        if dry_run or count == 0:
            break
        print(f"Verified and migrated {total} matches", flush=True)
    print(f"{'Dry run verified' if dry_run else 'Migration completed'}: {total} matches", flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    asyncio.run(main(args.dry_run))
