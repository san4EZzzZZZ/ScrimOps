"""Small, bounded experiment for publicly accessible Arena Match-V5 queues.

Uses the same HTTP client, regional pacing and persisted request budget as the
main collector. A definitive access denial latches the experiment off; it never
retries a denied route or changes the existing Ranked/ARAM worker state.
"""
import json
import logging
import os
import re
import time
from urllib.parse import quote

import httpx
from sqlalchemy import text
from app.analytics_patch import normalize_patch
from app.riot_erasure import document_fingerprints, fingerprints, is_suppressed
from app.riot_gate import wait_for_slot, observe_limits, record_retry, GateBusy, GateUnavailable, method_label
from app.riot_policy import visible_identity

log=logging.getLogger(__name__)
# Official queue list: https://static.developer.riotgames.com/docs/lol/queues.json
ARENA_QUEUES=(1700,1710)
INTERVAL=max(60,min(3600,int(os.getenv("COLLECTOR_ARENA_INTERVAL_SECONDS","120"))))
ENABLED=os.getenv("COLLECTOR_ARENA_DISCOVERY","1")=="1"
MAX_OWN_SEEDS=5000
MAX_PENDING=2000
ARENA_DDL=(
    """CREATE TABLE IF NOT EXISTS arena_probe_state (
        platform TEXT PRIMARY KEY, next_run TIMESTAMPTZ NOT NULL DEFAULT now(),
        next_queue INTEGER NOT NULL DEFAULT 1700, state TEXT NOT NULL DEFAULT 'searching',
        blocked BOOLEAN NOT NULL DEFAULT false, http_status INTEGER,
        scans BIGINT NOT NULL DEFAULT 0, last_activity TIMESTAMPTZ NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS arena_probe_scan (
        platform TEXT NOT NULL,queue_id INTEGER NOT NULL,puuid TEXT NOT NULL,
        checked_at TIMESTAMPTZ,next_check_at TIMESTAMPTZ,
        observed BOOLEAN NOT NULL DEFAULT false, PRIMARY KEY(platform,queue_id,puuid))""",
    """CREATE INDEX IF NOT EXISTS ix_arena_scan_due ON arena_probe_scan(platform,queue_id,next_check_at)""",
    """CREATE TABLE IF NOT EXISTS arena_probe_pending (
        platform TEXT NOT NULL,match_id TEXT NOT NULL,queue_id INTEGER NOT NULL,seed_puuid TEXT NOT NULL,
        added_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(platform,match_id))""",
    """CREATE TABLE IF NOT EXISTS arena_probe_rejected (
        platform TEXT NOT NULL,match_id TEXT NOT NULL, rejected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY(platform,match_id))""",
    """CREATE TABLE IF NOT EXISTS arena_match (
        platform TEXT NOT NULL,match_id TEXT NOT NULL,queue_id INTEGER NOT NULL,
        patch TEXT NOT NULL,started_at BIGINT NOT NULL,team_count INTEGER NOT NULL,team_size INTEGER NOT NULL,
        placements JSONB NOT NULL,subject_digests TEXT[] NOT NULL,
        PRIMARY KEY(platform,match_id))""",
    """CREATE INDEX IF NOT EXISTS ix_arena_match_subjects ON arena_match USING gin(subject_digests)""",
    """CREATE INDEX IF NOT EXISTS ix_arena_match_patch ON arena_match(platform,queue_id,patch)""",
)

async def ensure_arena_tables(db):
    for ddl in ARENA_DDL:await db.execute(text(ddl))


def decode_arena(info,expected_queue,shard,owner):
    """Validate actual team placements, not a Summoner's Rift win/loss proxy.
    Returns anonymous champion results and private erasure hashes only.
    Reject incomplete/unknown formats instead of guessing placement data.
    """
    if not isinstance(info,dict) or expected_queue not in ARENA_QUEUES:return None
    if (info.get("queueId")!=expected_queue or info.get("gameMode")!="CHERRY"
        or info.get("gameType","MATCHED_GAME")!="MATCHED_GAME"
        or not isinstance(info.get("gameDuration"),(int,float)) or info["gameDuration"]<300
        or not isinstance(info.get("gameStartTimestamp"),int) or info["gameStartTimestamp"]<=0
        or (info.get("platformId") and (not isinstance(info["platformId"],str) or info["platformId"].upper()!=shard.upper()))):return None
    patch=normalize_patch(info.get("gameVersion"))
    ps=info.get("participants")
    if patch in ("unknown","DEMO") or not isinstance(ps,list) or not 8<=len(ps)<=24:return None
    groups={};ids=set();results=[]
    for p in ps:
        if not isinstance(p,dict):return None
        pid=p.get("puuid");champ=p.get("championName");cid=p.get("championId")
        team=p.get("playerSubteamId");place=p.get("subteamPlacement") or p.get("placement")
        if (not isinstance(pid,str) or not pid or pid in ids or not isinstance(champ,str) or not champ
            or type(cid)!=int or cid<=0 or type(team)!=int or team<0 or type(place)!=int or place<=0):return None
        ids.add(pid);groups.setdefault(team,[]).append(place)
        results.append({"champion_id":cid,"champion":champ,"placement":place})
    sizes={len(v) for v in groups.values()}
    k=len(groups)
    if owner not in ids or len(sizes)!=1 or sizes.pop() not in (2,3) or k<4:return None
    if any(len(set(v))!=1 for v in groups.values()) or sorted(v[0] for v in groups.values())!=list(range(1,k+1)):return None
    return {"patch":patch,"started_at":info["gameStartTimestamp"],"team_count":k,
            "team_size":len(ps)//k,"placements":results,"subject_digests":sorted(document_fingerprints(info))}


class ArenaProbe:
    def __init__(self,sessions,platform,shard,routing,client,reserve_request):
        self.sessions=sessions;self.platform=platform;self.shard=shard;self.routing=routing
        self.client=client;self.reserve_request=reserve_request

    async def claim(self):
        async with self.sessions.begin() as db:
            await db.execute(text("INSERT INTO arena_probe_state(platform) VALUES (:p) ON CONFLICT DO NOTHING"),{"p":self.platform})
            row=(await db.execute(text("""UPDATE arena_probe_state SET
                next_run=now()+make_interval(secs=>:interval),last_activity=now()
                WHERE platform=:p AND NOT blocked AND next_run<=now()
                RETURNING next_queue,scans"""),{"p":self.platform,"interval":INTERVAL})).first()
            return tuple(row) if row else None

    async def state(self,name,status=None,blocked=False):
        async with self.sessions.begin() as db:
            await db.execute(text("""UPDATE arena_probe_state SET state=:s,http_status=:http,
                blocked=blocked OR :blocked,last_activity=now() WHERE platform=:p"""),
                {"p":self.platform,"s":name,"http":status,"blocked":blocked})

    async def fetch(self,path):
        """One request only; never sleep/retry in this experimental path."""
        method=method_label(path)
        try:
            await wait_for_slot(self.sessions,max_wait=3,host=self.routing,method=method)
            if not await self.reserve_request(self.routing):
                await self.state("shared_budget_wait");return None
            response=await self.client.get(f"https://{self.routing}.api.riotgames.com{path}")
            await observe_limits(self.sessions,response.headers,host=self.routing,method=method,status=response.status_code)
            if response.status_code==429:
                await record_retry(self.sessions,response.headers.get("Retry-After"),host=self.routing)
                await self.state("rate_limited",429);return None
            if response.status_code in (400,401,403):
                await self.state("access_stopped",response.status_code,True)
                log.warning("Arena probe stopped after Riot HTTP %s",response.status_code)
                return None
            if response.status_code==404:return (404,None)
            if response.status_code!=200:
                await self.state("upstream_wait",response.status_code);return None
            return (200,response.json())
        except (GateBusy,GateUnavailable,httpx.RequestError,ValueError):
            await self.state("upstream_wait");return None

    async def candidate(self,queue,scans):
        # A discovered Arena participant is a productive seed, but independent
        # ranked/ARAM exploration still gets every fifth selection.
        async with self.sessions() as db:
            row=await db.scalar(text("""WITH candidates AS (
                SELECT puuid FROM collector_queue WHERE platform=:p
                UNION SELECT puuid FROM collector_aram_seed WHERE platform=:p
                UNION SELECT puuid FROM arena_probe_scan WHERE platform=:p AND queue_id=:q AND observed
              ) SELECT c.puuid FROM candidates c LEFT JOIN arena_probe_scan s
                ON s.platform=:p AND s.queue_id=:q AND s.puuid=c.puuid
                WHERE COALESCE(s.next_check_at,now())<=now()
                ORDER BY CASE WHEN COALESCE(s.observed,false)=:prefer THEN 0 ELSE 1 END,
                s.checked_at ASC NULLS FIRST,random() LIMIT 1"""),
                {"p":self.platform,"q":queue,"prefer":scans%5!=4})
            return row

    async def scan(self,queue,scans):
        pid=await self.candidate(queue,scans)
        if not pid:
            async with self.sessions.begin() as db:
                await db.execute(text("UPDATE arena_probe_state SET state='waiting_seeds',next_queue=:q,last_activity=now() WHERE platform=:p"),
                    {"p":self.platform,"q":1710 if queue==1700 else 1700})
            return
        if await is_suppressed(fingerprints(puuid=pid),self.sessions):
            # Erasure removes source candidates. Do not retain a suppressed ID
            # in the Arena pool or make an outbound request.
            async with self.sessions.begin() as db:
                await db.execute(text("""DELETE FROM arena_probe_scan WHERE platform=:p AND puuid=:id"""),{"p":self.platform,"id":pid})
            await self.state("suppressed_seed");return
        start=int(time.time())-14*86400
        out=await self.fetch(f"/lol/match/v5/matches/by-puuid/{quote(pid,safe='')}/ids?startTime={start}&queue={queue}&count=10")
        if out is None:return
        status,result=out
        if status==200 and not isinstance(result,list):
            await self.state("invalid_response");return
        prefix=self.shard.upper()+"_"
        ids=list(dict.fromkeys(mid for mid in result or [] if isinstance(mid,str) and re.fullmatch(re.escape(prefix)+r"[0-9]{1,20}",mid)))[:10]
        async with self.sessions.begin() as db:
            pending=await db.scalar(text("SELECT count(*) FROM arena_probe_pending WHERE platform=:p"),{"p":self.platform})
            await db.execute(text("""INSERT INTO arena_probe_pending(platform,match_id,queue_id,seed_puuid)
                SELECT :p,id,:q,:seed FROM unnest(CAST(:ids AS text[])) u(id)
                WHERE NOT EXISTS(SELECT 1 FROM arena_match a WHERE a.platform=:p AND a.match_id=id)
                AND NOT EXISTS(SELECT 1 FROM arena_probe_rejected a WHERE a.platform=:p AND a.match_id=id AND a.rejected_at>now()-interval '1 day')
                ON CONFLICT DO NOTHING"""),{"p":self.platform,"q":queue,"seed":pid,"ids":ids[:max(0,MAX_PENDING-pending)]})
            await db.execute(text("""INSERT INTO arena_probe_scan(platform,queue_id,puuid,checked_at,next_check_at)
                VALUES (:p,:q,:id,now(),now()+interval '1 day')
                ON CONFLICT(platform,queue_id,puuid) DO UPDATE SET checked_at=now(),next_check_at=now()+interval '1 day'"""),
                {"p":self.platform,"q":queue,"id":pid})
            await db.execute(text("""UPDATE arena_probe_state SET scans=scans+1,next_queue=:next,state=:s,http_status=:http,last_activity=now()
                WHERE platform=:p"""),{"p":self.platform,"next":1710 if queue==1700 else 1700,"s":"matches_found" if ids else "searching","http":status})

    async def detail(self,row):
        mid=row["match_id"];owner=row["seed_puuid"];q=row["queue_id"]
        if await is_suppressed(fingerprints(puuid=owner),self.sessions):
            async with self.sessions.begin() as db:
                await db.execute(text("DELETE FROM arena_probe_pending WHERE platform=:p AND match_id=:id"),{"p":self.platform,"id":mid})
            return
        out=await self.fetch(f"/lol/match/v5/matches/{quote(mid,safe='')}")
        if out is None:return
        status,body=out
        info=body.get("info") if isinstance(body,dict) else None
        actual=body.get("metadata",{}).get("matchId",mid) if isinstance(body,dict) and isinstance(body.get("metadata",{}),dict) else None
        result=decode_arena(info,q,self.shard,owner) if actual==mid else None
        if result and await is_suppressed(set(result["subject_digests"]),self.sessions):result=None
        async with self.sessions.begin() as db:
            params={"p":self.platform,"id":mid}
            if result:
                data={**params,**result,"q":q,"placements":json.dumps(result["placements"])}
                inserted=await db.execute(text("""INSERT INTO arena_match(platform,match_id,queue_id,patch,started_at,team_count,team_size,placements,subject_digests)
                    VALUES (:p,:id,:q,:patch,:started_at,:team_count,:team_size,CAST(:placements AS jsonb),CAST(:subject_digests AS text[]))
                    ON CONFLICT DO NOTHING RETURNING match_id"""),data)
                if inserted.scalar_one_or_none():
                    # Only new public match participants with complete visible Riot IDs become private seeds.
                    owned=await db.scalar(text("SELECT count(*) FROM arena_probe_scan WHERE platform=:p AND queue_id=:q AND observed"),{"p":self.platform,"q":q})
                    visible=[p["puuid"] for p in info["participants"] if visible_identity(p)]
                    for pid in visible[:max(0,MAX_OWN_SEEDS-owned)]:
                        await db.execute(text("""INSERT INTO arena_probe_scan(platform,queue_id,puuid,observed)
                            VALUES (:p,:q,:seed,true) ON CONFLICT(platform,queue_id,puuid) DO UPDATE SET observed=true"""),{"p":self.platform,"q":q,"seed":pid})
                await db.execute(text("UPDATE arena_probe_state SET state='collecting',last_activity=now() WHERE platform=:p"),params)
            else:
                await db.execute(text("""INSERT INTO arena_probe_rejected(platform,match_id) VALUES (:p,:id)
                    ON CONFLICT(platform,match_id) DO UPDATE SET rejected_at=now()"""),params)
                if isinstance(info,dict):
                    ps=info.get("participants")
                    log.info("Arena sample unavailable or invalid: queue=%s players=%s",
                        q,len(ps) if isinstance(ps,list) else 0)
                await db.execute(text("UPDATE arena_probe_state SET state='unsupported_format',last_activity=now() WHERE platform=:p"),params)
            await db.execute(text("DELETE FROM arena_probe_pending WHERE platform=:p AND match_id=:id"),params)

    async def step(self):
        lease=await self.claim()
        if not lease:return
        q,scans=lease
        async with self.sessions() as db:
            pending=(await db.execute(text("""SELECT match_id,queue_id,seed_puuid FROM arena_probe_pending
                WHERE platform=:p ORDER BY added_at,match_id LIMIT 2"""),{"p":self.platform})).mappings().all()
        if pending:
            # One detail per scheduled step: hard upper bound on traffic.
            await self.detail(pending[0])
        else:
            await self.scan(q,scans)
