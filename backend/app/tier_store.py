"""Indexed private match projections and materialized tier responses.

The worker updates snapshots. Public reads do not decompress/recalculate archives.
"""
import json
from sqlalchemy import text
from app.analytics_patch import normalize_patch
from app.tier_engine import (ROLES,RANKS,RANK_FILTERS,rank_members,ordered_patches,score_rows,
                             MIN_GAMES,RANK_WINDOW_MS,VERSION,QUEUES,UNRANKED_ROLE)
from app.builds import unpack_archive
from app.riot_policy import stored_identity_visible
from app.rank_season import same_rank_season_sql
from app.lane_metrics import LANE_DDL,LANE_MIN_GAMES,lane_stats

DDL=(
"""CREATE TABLE IF NOT EXISTS collector_rank_snapshots (
    platform TEXT NOT NULL, puuid TEXT NOT NULL, day BIGINT NOT NULL,
    observed_at BIGINT NOT NULL, tier TEXT NOT NULL, division TEXT,
    PRIMARY KEY(platform,puuid,day))""",
"""CREATE INDEX IF NOT EXISTS ix_rank_snapshot_lookup ON collector_rank_snapshots(platform,puuid,observed_at)""",
"""CREATE TABLE IF NOT EXISTS collector_seed_cursor (
    platform TEXT NOT NULL, source TEXT NOT NULL, next_page INTEGER NOT NULL DEFAULT 1,
    last_scan TIMESTAMPTZ, PRIMARY KEY(platform,source))""",
"""CREATE TABLE IF NOT EXISTS collector_pending (
    platform TEXT NOT NULL, match_id TEXT NOT NULL, seed_puuid TEXT NOT NULL,
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(), ordinal INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(platform,match_id))""",
"""CREATE INDEX IF NOT EXISTS ix_pending_order ON collector_pending(platform,added_at,match_id)""",
"""CREATE TABLE IF NOT EXISTS collector_rejected (
    platform TEXT NOT NULL, match_id TEXT NOT NULL, rejected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY(platform,match_id))""",
"""CREATE TABLE IF NOT EXISTS tier_match (
    platform TEXT NOT NULL, match_id TEXT NOT NULL, patch TEXT NOT NULL, started_at BIGINT NOT NULL,
    bans INTEGER[], eligible BOOLEAN NOT NULL DEFAULT true, PRIMARY KEY(platform,match_id),
    FOREIGN KEY(platform,match_id) REFERENCES collector_match_archive(platform,match_id) ON DELETE CASCADE)""",
"""CREATE INDEX IF NOT EXISTS ix_tier_match_patch ON tier_match(platform,patch,started_at)""",
"""CREATE TABLE IF NOT EXISTS tier_observation (
    platform TEXT NOT NULL, match_id TEXT NOT NULL, slot INTEGER NOT NULL,
    puuid TEXT, champion_id INTEGER NOT NULL, champion TEXT NOT NULL, role TEXT NOT NULL,
    win BOOLEAN NOT NULL, ranked_tier TEXT, rank_distance BIGINT,
    PRIMARY KEY(platform,match_id,slot),
    FOREIGN KEY(platform,match_id) REFERENCES tier_match(platform,match_id) ON DELETE CASCADE)""",
"""CREATE INDEX IF NOT EXISTS ix_tier_observation_rank ON tier_observation(platform,ranked_tier,match_id,role)""",
"""CREATE INDEX IF NOT EXISTS ix_tier_observation_champ ON tier_observation(platform,lower(champion),role,ranked_tier,match_id)""",
"""CREATE INDEX IF NOT EXISTS ix_tier_observation_player ON tier_observation(platform,puuid) WHERE puuid IS NOT NULL""",
"""CREATE TABLE IF NOT EXISTS tier_snapshot (
    platform TEXT NOT NULL, patch TEXT NOT NULL, rank_filter TEXT NOT NULL, version INTEGER NOT NULL,
    payload JSONB NOT NULL, generated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY(platform,patch,rank_filter))""",
"""CREATE TABLE IF NOT EXISTS tier_dirty (platform TEXT NOT NULL, patch TEXT NOT NULL, PRIMARY KEY(platform,patch))""",
"""CREATE INDEX IF NOT EXISTS ix_collector_archive_order ON collector_match_archive(platform,collected_at DESC,match_id)""",
"""CREATE INDEX IF NOT EXISTS ix_collector_archive_patch ON collector_match_archive(platform, (stats->>'game_version'))""",
)

MODE_DDL=(
    "ALTER TABLE tier_match ADD COLUMN IF NOT EXISTS queue_id INTEGER NOT NULL DEFAULT 420",
    "ALTER TABLE collector_pending ADD COLUMN IF NOT EXISTS queue_id INTEGER NOT NULL DEFAULT 420",
    "ALTER TABLE tier_snapshot ADD COLUMN IF NOT EXISTS queue_id INTEGER NOT NULL DEFAULT 420",
    """DO $$ BEGIN
      IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='tier_snapshot'::regclass
                    AND contype='p' AND pg_get_constraintdef(oid) LIKE '%queue_id%') THEN
        ALTER TABLE tier_snapshot DROP CONSTRAINT tier_snapshot_pkey;
        ALTER TABLE tier_snapshot ADD PRIMARY KEY(platform,queue_id,patch,rank_filter);
      END IF;
    END $$""",
    "CREATE INDEX IF NOT EXISTS ix_tier_match_mode_patch ON tier_match(platform,queue_id,patch,started_at)",
    "CREATE INDEX IF NOT EXISTS ix_pending_mode_order ON collector_pending(platform,queue_id,added_at,match_id)",
    """CREATE TABLE IF NOT EXISTS collector_mode_scan (
      platform TEXT NOT NULL,puuid TEXT NOT NULL,queue_id INTEGER NOT NULL,
      last_discovery_at BIGINT,next_check_at TIMESTAMPTZ,empty_scans INTEGER NOT NULL DEFAULT 0,
      PRIMARY KEY(platform,puuid,queue_id),
      FOREIGN KEY(platform,puuid) REFERENCES collector_queue(platform,puuid) ON DELETE CASCADE)""",
)

# Private discovery identifiers for public ARAM only; never join to rank projections.
ARAM_SEED_DDL=(
    """CREATE TABLE IF NOT EXISTS collector_aram_seed (
        platform TEXT NOT NULL, puuid TEXT NOT NULL,
        added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        last_discovery_at BIGINT, next_check_at TIMESTAMPTZ,
        empty_scans INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(platform,puuid))""",
    "CREATE INDEX IF NOT EXISTS ix_aram_seed_due ON collector_aram_seed(platform,next_check_at,last_discovery_at)",
)

async def ensure_aram_seed_table(db):
    for statement in ARAM_SEED_DDL:await db.execute(text(statement))

async def ensure_tier_tables(db):
    for statement in DDL:await db.execute(text(statement))
    for statement in MODE_DDL:await db.execute(text(statement))
    await ensure_aram_seed_table(db)
    for statement in LANE_DDL:await db.execute(text(statement))


def valid_match(match):
    stamp=match.get("started_at")
    duration=match.get("duration_seconds")
    queue=match.get("queue_id")
    participants=match.get("participants")
    if not (queue in QUEUES and match.get("game_type","MATCHED_GAME")=="MATCHED_GAME"
            and isinstance(stamp,int) and stamp>0 and isinstance(duration,(int,float))
            and duration>=300 and isinstance(participants,list)):
        return False
    def valid(p):
        return (isinstance(p,dict) and isinstance(p.get("champion_id"),int)
                and p["champion_id"]>0 and isinstance(p.get("win"),bool))
    if queue==420:
        return any(valid(p) and p.get("role") in ROLES for p in participants)
    # ARAM has no lane assignments. A complete balanced 5v5 sample is essential.
    return (len(participants)==10 and all(valid(p) and isinstance(p.get("champion"),str)
            and p["champion"] and isinstance(p.get("puuid"),str) and p["puuid"] for p in participants)
            and len({p["puuid"] for p in participants})==10
            and sum(p["win"] for p in participants)==5)


async def project_match(db,platform,match_id,match):
    """Idempotent. Insert marker even for invalid historical records to avoid endless retries."""
    eligible=bool(match and valid_match(match))
    patch=normalize_patch(match.get("game_version")) if eligible else "unknown"
    stamp=match["started_at"] if eligible else 0
    queue=match.get("queue_id",420) if match else 420
    queue=queue if queue in QUEUES else 420
    bans=match.get("bans") if eligible and queue==420 else None
    bans=sorted({int(x) for x in bans if isinstance(x,int) and x>0}) if isinstance(bans,list) else None
    insert=await db.execute(text("""INSERT INTO tier_match(platform,match_id,patch,started_at,bans,eligible,queue_id)
      VALUES (:p,:id,:patch,:stamp,CAST(:bans AS integer[]),:eligible,:queue)
      ON CONFLICT DO NOTHING RETURNING match_id"""),{"p":platform,"id":match_id,"patch":patch,"stamp":stamp,"bans":bans,"eligible":eligible,"queue":queue})
    if not insert.scalar_one_or_none() or not eligible:return False
    await db.execute(text("INSERT INTO tier_dirty(platform,patch) VALUES (:p,:patch) ON CONFLICT(platform,patch) DO UPDATE SET patch=EXCLUDED.patch"),{"p":platform,"patch":patch})
    values=[]
    # Slot is local match participant index, private; no identity is published.
    seen=set()
    for slot,p in enumerate(match["participants"][:10]):
        if not isinstance(p,dict):continue
        cid=p.get("champion_id");champion=p.get("champion");role=p.get("role") if queue==420 else UNRANKED_ROLE;win=p.get("win")
        if not isinstance(cid,int) or cid<=0 or not isinstance(champion,str) or not champion or role not in (ROLES if queue==420 else (UNRANKED_ROLE,)) or not isinstance(win,bool):continue
        puuid=p.get("puuid")
        if not isinstance(puuid,str) or not puuid:puuid=None
        if puuid and puuid in seen:continue
        if puuid:seen.add(puuid)
        # Hidden/unknown identities may contribute anonymous champion outcomes only.
        # Never correlate an ARAM participant or a hidden ranked participant with ranks.
        linked_puuid=puuid if queue==420 and stored_identity_visible(p) else None
        values.append({"p":platform,"id":match_id,"slot":slot,"puuid":linked_puuid,"cid":cid,"champ":champion,"role":role,"win":win})
    if values:
        await db.execute(text("""INSERT INTO tier_observation(platform,match_id,slot,puuid,champion_id,champion,role,win)
          VALUES (:p,:id,:slot,:puuid,:cid,:champ,:role,:win) ON CONFLICT DO NOTHING"""),values)
        if queue==420:await db.execute(text(f"""UPDATE tier_observation o SET ranked_tier=r.tier,rank_distance=abs(r.observed_at-:stamp)
          FROM collector_rank_snapshots r
          WHERE o.platform=:p AND o.match_id=:id AND r.platform=o.platform AND r.puuid=o.puuid
            AND r.observed_at BETWEEN :lo AND :hi
            AND {same_rank_season_sql(":stamp","r.observed_at")}
            AND NOT EXISTS (SELECT 1 FROM collector_rank_snapshots closer WHERE closer.platform=r.platform AND closer.puuid=r.puuid
              AND closer.observed_at BETWEEN :lo AND :hi
              AND {same_rank_season_sql(":stamp","closer.observed_at")} AND
              (abs(closer.observed_at-:stamp),closer.observed_at)<(abs(r.observed_at-:stamp),r.observed_at))"""),
          {"p":platform,"id":match_id,"stamp":stamp,"lo":stamp-RANK_WINDOW_MS,"hi":stamp+RANK_WINDOW_MS})
    return bool(values)


async def store_rank_page(db,platform,players,tier,division,stamp):
    """Full League-V4 page provides official rank observations without one call/player."""
    if tier not in RANKS:return 0
    unique={}
    for player in players:
        pid=player.get("puuid")
        if not isinstance(pid,str) or not pid:continue
        actual_tier=player.get("tier",tier)
        if actual_tier not in RANKS:continue
        rank=player.get("rank",division)
        unique[pid]={"p":platform,"puuid":pid,"stamp":stamp,"day":stamp//21600000,"tier":actual_tier,
                     "division":rank if rank in ("I","II","III","IV") else None}
    values=list(unique.values())
    if not values:return 0
    await db.execute(text("""INSERT INTO collector_rank_snapshots(platform,puuid,day,observed_at,tier,division)
        VALUES (:p,:puuid,:day,:stamp,:tier,:division)
        ON CONFLICT(platform,puuid,day) DO NOTHING"""),values)
    # Enrich already ingested games only if this factual observation is closer.
    for start in range(0,len(values),500):
        pids=[v["puuid"] for v in values[start:start+500]]
        changed=await db.execute(text(f"""UPDATE tier_observation o SET ranked_tier=r.tier,rank_distance=abs(r.observed_at-m.started_at)
           FROM tier_match m, collector_rank_snapshots r
           WHERE o.platform=:p AND o.platform=m.platform AND o.match_id=m.match_id AND o.puuid=ANY(CAST(:ids AS text[]))
              AND m.queue_id=420 AND r.platform=o.platform AND r.puuid=o.puuid AND r.day=:day
              AND abs(r.observed_at-m.started_at)<=:window
              AND {same_rank_season_sql("m.started_at","r.observed_at")}
              AND (o.rank_distance IS NULL OR abs(r.observed_at-m.started_at)<o.rank_distance) RETURNING m.patch"""),
           {"p":platform,"ids":pids,"day":stamp//21600000,"window":RANK_WINDOW_MS})
        dirty=set(changed.scalars().all())
        if dirty:await db.execute(text("INSERT INTO tier_dirty(platform,patch) VALUES (:p,:patch) ON CONFLICT(platform,patch) DO UPDATE SET patch=EXCLUDED.patch"),[{"p":platform,"patch":patch} for patch in dirty])
    return len(values)


async def project_missing(db,platform,limit=250):
    """Bounded backfill of old canonical archive. Original payload is never modified."""
    rows=(await db.execute(text("""SELECT a.match_id,a.payload,a.stats FROM collector_match_archive a
      LEFT JOIN tier_match m ON a.platform=m.platform AND a.match_id=m.match_id
      WHERE a.platform=:p AND m.match_id IS NULL ORDER BY a.collected_at DESC,a.match_id LIMIT :lim"""),{"p":platform,"lim":limit})).mappings().all()
    for row in rows:
        match=unpack_archive(bytes(row["payload"]))
        # An unreadable payload is marked noneligible, not guessed from partial data.
        await project_match(db,platform,row["match_id"],match)
    return len(rows)


async def available_patches(db,platform,queue_id=420):
    values=(await db.execute(text("SELECT DISTINCT patch FROM tier_match WHERE platform=:p AND queue_id=:queue AND eligible"),{"p":platform,"queue":queue_id})).scalars().all()
    return ordered_patches(values)


async def materialize(db,platform,patch,queue_id=420):
    """Compute each rank slice from one grouped scan + per-match rank membership.

    No rank assignment derived from seed. Bans for rank slices are deliberately null:
    ban information belongs to the whole lobby and cannot be assigned to one rank.
    """
    params={"p":platform,"patch":patch,"queue":queue_id}
    rows=(await db.execute(text("""SELECT o.ranked_tier,o.champion_id,o.champion,o.role,count(*) AS games,
       count(*) FILTER(WHERE o.win) AS wins FROM tier_observation o JOIN tier_match m USING(platform,match_id)
       WHERE m.platform=:p AND m.patch=:patch AND m.queue_id=:queue AND m.eligible GROUP BY o.ranked_tier,o.champion_id,o.champion,o.role"""),params)).mappings().all()
    totals=(await db.execute(text("""SELECT count(*) AS matches,count(*) FILTER(WHERE bans IS NOT NULL) AS ban_sample
         FROM tier_match WHERE platform=:p AND patch=:patch AND queue_id=:queue AND eligible"""),params)).mappings().one()
    ban_rows=(await db.execute(text("""SELECT b,count(*) FROM tier_match m CROSS JOIN LATERAL unnest(m.bans) b
         WHERE platform=:p AND patch=:patch AND queue_id=:queue AND eligible GROUP BY b"""),params)).all()
    ban_map={int(k):int(v) for k,v in ban_rows}
    # Counts of distinct matches for each rank/filter, not sums of rows.
    memberships=(await db.execute(text("""SELECT ranked_tier,count(DISTINCT o.match_id) AS n
         FROM tier_observation o JOIN tier_match m USING(platform,match_id)
         WHERE m.platform=:p AND m.patch=:patch AND m.queue_id=:queue AND m.eligible AND o.ranked_tier IS NOT NULL GROUP BY ranked_tier"""),params)).all()
    match_counts=dict(memberships)
    group_counts=(await db.execute(text("""SELECT count(DISTINCT o.match_id) FILTER(WHERE o.ranked_tier IN ('EMERALD','DIAMOND','MASTER','GRANDMASTER','CHALLENGER')) AS emerald,
      count(DISTINCT o.match_id) FILTER(WHERE o.ranked_tier IN ('DIAMOND','MASTER','GRANDMASTER','CHALLENGER')) AS diamond,
      count(DISTINCT o.match_id) FILTER(WHERE o.ranked_tier IN ('MASTER','GRANDMASTER','CHALLENGER')) AS master
      FROM tier_observation o JOIN tier_match m USING(platform,match_id) WHERE m.platform=:p AND m.patch=:patch AND m.queue_id=:queue AND m.eligible"""),params)).mappings().one()
    match_counts.update({"EMERALD_PLUS":group_counts["emerald"],"DIAMOND_PLUS":group_counts["diamond"],"MASTER_PLUS":group_counts["master"]})
    lanes=[]
    if queue_id==420:
        lanes=(await db.execute(text("""SELECT o.ranked_tier,o.champion_id,o.role,
            count(*) AS n,count(*) FILTER(WHERE l.gold_diff>0) AS w,
            count(*) FILTER(WHERE l.gold_diff=0) AS ties,
            sum(l.gold_diff) AS gold,sum(l.xp_diff) AS xp,sum(l.cs_diff) AS cs
            FROM lane_observation l JOIN tier_observation o USING(platform,match_id,slot)
            JOIN tier_match m USING(platform,match_id)
            WHERE m.platform=:p AND m.patch=:patch AND m.queue_id=420 AND m.eligible
            GROUP BY o.ranked_tier,o.champion_id,o.role"""),params)).mappings().all()
    snapshots=[]
    for rank in (RANK_FILTERS if queue_id==420 else ("ALL",)):
        combined={}
        for r in rows:
            if rank!="ALL" and r["ranked_tier"] not in rank_members(rank):continue
            key=(r["champion_id"],r["role"])
            entry=combined.setdefault(key,{"champion_id":r["champion_id"],"champion":r["champion"],"role":r["role"],"games":0,"wins":0})
            entry["games"]+=r["games"];entry["wins"]+=r["wins"]
        if queue_id==420:
            early={}
            for r in lanes:
                if rank!="ALL" and r["ranked_tier"] not in rank_members(rank):continue
                values=early.setdefault((r["champion_id"],r["role"]),[0]*6)
                for i,k in enumerate(("n","w","ties","gold","xp","cs")):values[i]+=int(r[k] or 0)
            for key,entry in combined.items():
                entry.update(lane_stats(*early.get(key,[0]*6),entry["role"]))
        public={"matches_analyzed":int(totals["matches"] if rank=="ALL" else match_counts.get(rank,0)),
                "observations":sum(v["games"] for v in combined.values()),"min_games":MIN_GAMES,
                "lane_min_games":LANE_MIN_GAMES if queue_id==420 else None,
                "tiers":score_rows(combined.values(),bans=ban_map if rank=="ALL" else None,
                                   ban_sample=totals["ban_sample"] if rank=="ALL" else 0)}
        snapshots.append({**params,"rank":rank,"version":VERSION,"payload":json.dumps(public,ensure_ascii=False,separators=(",",":"))})
    await db.execute(text("""INSERT INTO tier_snapshot(platform,queue_id,patch,rank_filter,version,payload)
        VALUES (:p,:queue,:patch,:rank,:version,CAST(:payload AS jsonb)) ON CONFLICT(platform,queue_id,patch,rank_filter)
        DO UPDATE SET payload=EXCLUDED.payload,version=EXCLUDED.version,generated_at=now()"""),snapshots)
    return int(totals["matches"])


async def refresh_platform(db,platform,backfill=250):
    """Refresh four observed patches independently for each queue."""
    if backfill:await project_missing(db,platform,backfill)
    dirty=set((await db.execute(text("SELECT patch FROM tier_dirty WHERE platform=:p FOR UPDATE"),{"p":platform})).scalars())
    ranked_patches=[]
    for queue in QUEUES:
        patches=await available_patches(db,platform,queue)
        if queue==420:ranked_patches=patches
        existing=set((await db.execute(text("SELECT patch FROM tier_snapshot WHERE platform=:p AND queue_id=:queue AND rank_filter='ALL' AND version=:v"),{"p":platform,"queue":queue,"v":VERSION})).scalars())
        for patch in patches:
            if patch in dirty or patch not in existing:
                await materialize(db,platform,patch,queue)
        await db.execute(text("DELETE FROM tier_snapshot WHERE platform=:p AND queue_id=:queue AND NOT(patch=ANY(CAST(:patches AS text[])))"),{"p":platform,"queue":queue,"patches":patches})
    # Delete only the locked dirty markers, preserving concurrently inserted patches.
    if dirty:await db.execute(text("DELETE FROM tier_dirty WHERE platform=:p AND patch=ANY(CAST(:patches AS text[]))"),{"p":platform,"patches":list(dirty)})
    return ranked_patches


async def collector_coverage(db,platform):
    """Small aggregate diagnostic from materialized snapshots, without Riot calls."""
    # The status endpoint can be read before the worker has initialized tiers.
    if not await db.scalar(text("SELECT to_regclass('tier_snapshot') IS NOT NULL")):
        return {}
    available=(await db.execute(text("""SELECT DISTINCT queue_id,patch FROM tier_snapshot
        WHERE platform=:p AND version=:v AND queue_id IN (420,450)"""),
        {"p":platform,"v":VERSION})).all()
    result={}
    for mode,queue in (("ranked",420),("aram",450)):
        patches=ordered_patches([patch for q,patch in available if q==queue],limit=1)
        if not patches:continue
        rows=(await db.execute(text("""SELECT rank_filter,generated_at,
            (payload->>'matches_analyzed')::bigint AS matches,
            (payload->>'observations')::bigint AS observations,
            jsonb_array_length(payload->'tiers') AS champion_roles,
            (SELECT count(*) FROM jsonb_array_elements(payload->'tiers') entry WHERE entry->>'tier' IS NOT NULL) AS rated,
            (SELECT COALESCE(sum((entry->>'lane_games')::bigint),0) FROM jsonb_array_elements(payload->'tiers') entry) AS lane_observations,
            (SELECT count(*) FROM jsonb_array_elements(payload->'tiers') entry WHERE entry->>'lane_win_rate' IS NOT NULL) AS lane_rated
            FROM tier_snapshot WHERE platform=:p AND version=:v AND queue_id=:q AND patch=:patch"""),
            {"p":platform,"v":VERSION,"q":queue,"patch":patches[0]})).mappings().all()
        selected={row["rank_filter"]:row for row in rows}
        overall=selected.get("ALL")
        if overall is None:continue
        def fields(row):
            return {k:int(row[k] or 0) for k in ("matches","observations","champion_roles","rated")}
        summary={"patch":patches[0],"updated_at":overall["generated_at"].isoformat(),**fields(overall)}
        if queue==420:
            summary.update(lane_observations=int(overall["lane_observations"]),lane_rated=int(overall["lane_rated"]))
            # Exact ranks partition known observations. Combined rank filters
            # overlap and must never be counted a second time.
            counts={rank:fields(selected[rank]) for rank in RANKS if rank in selected}
            known=sum(r["observations"] for r in counts.values())
            summary.update(known_rank_observations=known,
                           known_rank_percent=round(100*known/summary["observations"],2) if summary["observations"] else None,
                           ranks=counts,
                           groups={rank:fields(selected[rank]) for rank in ("EMERALD_PLUS","DIAMOND_PLUS","MASTER_PLUS") if rank in selected})
        result[mode]=summary
    return result


async def read_tiers(db,platform,patch,rank,role,queue_id=420):
    available=(await db.execute(text("SELECT DISTINCT patch FROM tier_snapshot WHERE platform=:p AND queue_id=:queue AND version=:v"),
         {"p":platform,"queue":queue_id,"v":VERSION})).scalars().all()
    available=ordered_patches(available)
    selected=available[0] if patch=="auto" and available else "unknown" if patch=="auto" else patch
    row=(await db.execute(text("""SELECT payload,generated_at FROM tier_snapshot WHERE platform=:p AND queue_id=:queue AND patch=:patch
        AND rank_filter=:rank AND version=:v"""),{"p":platform,"queue":queue_id,"patch":selected,"rank":rank,"v":VERSION})).mappings().first() if selected in available else None
    result=dict(row["payload"]) if row else {"matches_analyzed":0,"observations":0,"min_games":MIN_GAMES,"tiers":[]}
    result["tiers"]=[r for r in result["tiers"] if role=="ALL" or r["role"]==role]
    result["observations"]=sum(r["games"] for r in result["tiers"])
    return {**result,"patch":selected,"available_patches":available,"updated_at":row["generated_at"].isoformat() if row else None}

async def champion_lane_stats(db,platform,patch,rank,champion,role,opponent=""):
    """Same role, patch and observed rank as tiers; optional actual opponent."""
    if not await db.scalar(text("SELECT to_regclass('lane_observation') IS NOT NULL")):return []
    rows=(await db.execute(text("""SELECT o.role,count(*) AS n,
        count(*) FILTER(WHERE l.gold_diff>0) AS w,count(*) FILTER(WHERE l.gold_diff=0) AS ties,
        sum(l.gold_diff) AS gold,sum(l.xp_diff) AS xp,sum(l.cs_diff) AS cs
        FROM tier_observation o JOIN lane_observation l USING(platform,match_id,slot)
        JOIN tier_match m USING(platform,match_id)
        WHERE m.platform=:p AND m.patch=:patch AND m.queue_id=420 AND m.eligible
            AND lower(o.champion)=lower(:champion)
            AND (:role='ALL' OR o.role=:role)
            AND (:rank='ALL' OR o.ranked_tier=ANY(CAST(:ranks AS text[])))
            AND (:opponent='' OR EXISTS(SELECT 1 FROM lane_observation el
                JOIN tier_observation e USING(platform,match_id,slot)
                WHERE e.platform=o.platform AND e.match_id=o.match_id
                AND e.role=o.role AND e.slot<>o.slot AND lower(e.champion)=lower(:opponent)))
        GROUP BY o.role ORDER BY o.role"""),
        {"p":platform,"patch":patch,"rank":rank,"ranks":list(rank_members(rank)),
         "champion":champion,"role":role,"opponent":opponent})).mappings().all()
    return [{"role":r["role"],**lane_stats(*(int(r[k] or 0) for k in ("n","w","ties","gold","xp","cs")),r["role"])} for r in rows]


async def indexed_build_matches(db,platform,patch,rank,champion,role,limit=600):
    """Bounded archive payloads, selected by indexed participant rows."""
    from app.purchase_features import PARSER_VERSION
    available=await available_patches(db,platform)
    selected=available[0] if patch=="auto" and available else "unknown" if patch=="auto" else patch
    if selected not in available:return selected,available,[],{},[]
    rows=(await db.execute(text("""WITH chosen AS (
        SELECT o.match_id,array_agg(o.slot) slots,m.started_at
        FROM tier_observation o JOIN tier_match m USING(platform,match_id)
        WHERE m.platform=:p AND m.patch=:patch AND m.queue_id=420 AND m.eligible AND lower(o.champion)=lower(:champ)
          AND (:role='ALL' OR o.role=:role)
          AND (:rank='ALL' OR o.ranked_tier=ANY(CAST(:ranks AS text[])))
        GROUP BY o.match_id,m.started_at ORDER BY m.started_at DESC,o.match_id LIMIT :lim)
        SELECT c.match_id,c.slots,a.payload,t.features FROM chosen c JOIN collector_match_archive a
        ON a.platform=:p AND a.match_id=c.match_id LEFT JOIN collector_timeline_features t
        ON t.platform=a.platform AND t.match_id=a.match_id AND t.parser_version=:parser
        ORDER BY c.started_at DESC,c.match_id"""),
        {"p":platform,"patch":selected,"champ":champion,"role":role,"rank":rank,
         "ranks":list(rank_members(rank)),"lim":limit,"parser":PARSER_VERSION})).mappings().all()
    matches=[];slots={};features=[]
    for row in rows:
        match=unpack_archive(bytes(row["payload"]))
        if not match:continue
        matches.append(match);slots[row["match_id"]]=set(row["slots"])
        participants=match.get("participants") or []
        chosen=[p for i,p in enumerate(participants) if i in slots[row["match_id"]]]
        # Old timeline features contain role/champion/win but not participant IDs.
        # Keep only unambiguous corresponding observations; no guessing in rank slices.
        def ident(p):return (p.get("champion"),p.get("role"),p.get("win"))
        if row["features"]:
            allowed={ident(p) for p in chosen if sum(ident(q)==ident(p) for q in participants)==1}
            features.append((row["match_id"],[f for f in row["features"] if isinstance(f,dict) and ident(f) in allowed]))
    return selected,available,matches,slots,features
