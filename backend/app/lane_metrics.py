"""Descriptive early-game role advantage, based only on completed Riot timelines."""
from sqlalchemy import text
from app.tier_engine import ROLES

LANE_MIN_GAMES=30
TARGET_MS=900_000
TOLERANCE_MS=15_000
LANE_DDL=(
    """CREATE TABLE IF NOT EXISTS lane_match_sample (
        platform TEXT NOT NULL, match_id TEXT NOT NULL, state TEXT NOT NULL,
        checked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY(platform,match_id),
        FOREIGN KEY(platform,match_id) REFERENCES tier_match(platform,match_id) ON DELETE CASCADE)""",
    """CREATE TABLE IF NOT EXISTS lane_observation (
        platform TEXT NOT NULL, match_id TEXT NOT NULL, slot INTEGER NOT NULL,
        gold_diff INTEGER NOT NULL, xp_diff INTEGER NOT NULL, cs_diff INTEGER NOT NULL,
        PRIMARY KEY(platform,match_id,slot),
        FOREIGN KEY(platform,match_id,slot) REFERENCES tier_observation(platform,match_id,slot) ON DELETE CASCADE)""",
)


def _integer(value):
    return type(value) is int and 0<=value<=1_000_000


def decode_lane(match,timeline):
    """Match archive slots to explicit timeline participant IDs within the same match.

    No positional inference if mapping, completed duration, frame, or role is ambiguous.
    The measure is gold lead, not causal player skill or a forecast.
    """
    if not isinstance(match,dict) or not isinstance(timeline,dict):return []
    duration=match.get("duration_seconds")
    if match.get("queue_id")!=420 or not isinstance(duration,(int,float)) or duration<900:return []
    participants=match.get("participants")
    info=timeline.get("info")
    metadata=timeline.get("metadata")
    if not isinstance(participants,list) or len(participants)!=10 or not isinstance(info,dict) or not isinstance(metadata,dict) or metadata.get("matchId")!=match.get("id"):return []
    mapping=info.get("participants")
    if not isinstance(mapping,list) or len(mapping)!=10:return []
    if not all(isinstance(p,dict) and isinstance(p.get("puuid"),str) and p["puuid"] and type(p.get("participantId")) is int and 1<=p["participantId"]<=10 for p in mapping):return []
    ids={p["puuid"]:p["participantId"] for p in mapping}
    if len(ids)!=10 or len(set(ids.values()))!=10:return []
    if not all(isinstance(p,dict) and isinstance(p.get("puuid"),str) and p["puuid"] in ids for p in participants):return []
    if len({p["puuid"] for p in participants})!=10:return []
    if any(type(p.get("team_id")) is not int or p["team_id"] not in (100,200) for p in participants):return []
    if sum(p["team_id"]==100 for p in participants)!=5:return []
    frames=info.get("frames")
    if not isinstance(frames,list):return []
    candidates=[f for f in frames if isinstance(f,dict) and type(f.get("timestamp")) is int and abs(f["timestamp"]-TARGET_MS)<=TOLERANCE_MS and f["timestamp"]<=duration*1000]
    if not candidates:return []
    frame=min(candidates,key=lambda f:abs(f["timestamp"]-TARGET_MS)).get("participantFrames")
    if not isinstance(frame,dict):return []
    metrics={}
    for i,p in enumerate(participants):
        pid=ids[p["puuid"]]
        f=frame.get(str(pid))
        if not isinstance(f,dict) or f.get("participantId")!=pid:continue
        vals=[f.get(k) for k in ("totalGold","xp","minionsKilled","jungleMinionsKilled")]
        if not all(_integer(v) for v in vals):continue
        gold,xp,cs,jungle=vals
        metrics[i]=(gold,xp,cs+jungle)
    rows=[]
    for role in ROLES:
        blue=[i for i,p in enumerate(participants) if p["team_id"]==100 and p.get("role")==role]
        red=[i for i,p in enumerate(participants) if p["team_id"]==200 and p.get("role")==role]
        if len(blue)!=1 or len(red)!=1:continue
        a,b=blue[0],red[0]
        if a not in metrics or b not in metrics:continue
        for slot,opponent in ((a,b),(b,a)):
            g,x,c=(v-w for v,w in zip(metrics[slot],metrics[opponent]))
            rows.append({"slot":slot,"opponent_slot":opponent,"gold_diff":g,"xp_diff":x,"cs_diff":c})
    return rows


async def store_lane_sample(db,platform,match_id,rows):
    """The canonical match owns these anonymous stats; erasure cascades both tables."""
    patch=await db.scalar(text("""SELECT patch FROM tier_match WHERE platform=:p
        AND match_id=:mid AND queue_id=420 AND eligible FOR KEY SHARE"""),{"p":platform,"mid":match_id})
    if not patch:return 0
    slots=set((await db.execute(text("SELECT slot FROM tier_observation WHERE platform=:p AND match_id=:mid"),
                               {"p":platform,"mid":match_id})).scalars())
    rows=[r for r in rows if r["slot"] in slots and r["opponent_slot"] in slots]
    marker=await db.scalar(text("""INSERT INTO lane_match_sample(platform,match_id,state)
          VALUES (:p,:mid,:state) ON CONFLICT DO NOTHING RETURNING match_id"""),
        {"p":platform,"mid":match_id,"state":"complete" if rows else "unavailable"})
    if not marker:return 0
    if rows:
        await db.execute(text("""INSERT INTO lane_observation(platform,match_id,slot,gold_diff,xp_diff,cs_diff)
          VALUES (:p,:mid,:slot,:gold_diff,:xp_diff,:cs_diff)"""),
          [{"p":platform,"mid":match_id,**r} for r in rows])
        await db.execute(text("INSERT INTO tier_dirty(platform,patch) VALUES (:p,:patch) ON CONFLICT(platform,patch) DO UPDATE SET patch=EXCLUDED.patch"),{"p":platform,"patch":patch})
    return len(rows)


def lane_stats(n,w,ties,gold,xp,cs,role):
    """Strictly more gold than opposite role = lane win. Ties are not wins."""
    enough=n>=LANE_MIN_GAMES
    return {"lane_games":n,"lane_wins":w,"lane_ties":ties,
            "lane_win_rate":round(100*w/n,1) if enough else None,
            "lane_gold_diff":round(gold/n) if enough else None,
            "lane_xp_diff":round(xp/n) if enough else None,
            "lane_cs_diff":round(cs/n,1) if enough and role!="UTILITY" else None}


# PostgreSQL built-in sha256 returns bytes. Modular weights match purchase_features.sampled
# exactly (unsigned first eight bytes mod 100), without requiring pgcrypto.
LANE_BUCKET_SQL="mod("+ "+".join(f"get_byte(sha256(convert_to(m.match_id,'UTF8')),{i})*{256**(7-i)%100}" for i in range(8))+",100)"
