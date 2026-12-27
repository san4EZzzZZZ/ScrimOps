"""Extract only comparable, public match timeline metrics.

Team sums use complete participant frames; missing fields are never treated as zero.
The 15-minute checkpoint is the latest frame at/before 15:00 within 60 seconds.
"""
from __future__ import annotations
from typing import Any

CHECKPOINT_MS=15*60*1000
TOLERANCE_MS=60*1000
VALID_ROLES={"TOP","JUNGLE","MIDDLE","BOTTOM","UTILITY"}


def number(value:Any)->bool:
    return isinstance(value,int) and not isinstance(value,bool) and value>=0


def make_timeline(match_id:str, participants:list[dict], frames:list[dict],
                  player_puuid:str|None, source:str) -> dict:
    valid=[p for p in participants if number(p.get("participantId")) and p.get("teamId") in (100,200)]
    by_id={p["participantId"]:p for p in valid}
    home=100
    owner=next((p for p in valid if player_puuid and p.get("puuid")==player_puuid),None)
    if owner:home=owner["teamId"]
    away=200 if home==100 else 100
    home_ids=[p["participantId"] for p in valid if p["teamId"]==home]
    away_ids=[p["participantId"] for p in valid if p["teamId"]==away]
    role=(owner.get("teamPosition") or owner.get("individualPosition")) if owner else None
    opponents=[p for p in valid if p["teamId"]==away and role in VALID_ROLES and
               (p.get("teamPosition") or p.get("individualPosition"))==role]
    opponent=opponents[0] if len(opponents)==1 else None

    def value(data:dict,pid:int,field:str):
        frame=data.get(str(pid)) or data.get(pid)
        val=frame.get(field) if isinstance(frame,dict) else None
        return val if number(val) else None

    result=[]
    for frame in frames[:181]:
        timestamp=frame.get("timestamp")
        data=frame.get("participantFrames")
        if not number(timestamp) or not isinstance(data,dict):continue
        left=[value(data,pid,"totalGold") for pid in home_ids]
        right=[value(data,pid,"totalGold") for pid in away_ids]
        if len(left)!=5 or len(right)!=5 or any(v is None for v in left+right):
            continue
        owner_cs=value(data,owner["participantId"],"minionsKilled") if owner else None
        opponent_cs=value(data,opponent["participantId"],"minionsKilled") if opponent else None
        result.append({"timestamp_seconds":timestamp//1000,"home_gold":sum(left),"away_gold":sum(right),
                       "gold_diff":sum(left)-sum(right),"player_cs":owner_cs,"opponent_cs":opponent_cs,
                       "cs_diff":owner_cs-opponent_cs if owner_cs is not None and opponent_cs is not None else None})
    # Duplicate timestamps are possible at the end; keep the last complete frame.
    points=sorted({p["timestamp_seconds"]:p for p in result}.values(),key=lambda p:p["timestamp_seconds"])
    eligible=[p for p in points if (CHECKPOINT_MS-TOLERANCE_MS)//1000<=p["timestamp_seconds"]<=CHECKPOINT_MS//1000]
    checkpoint=eligible[-1] if eligible else None
    team_players=[p for p in valid if p["teamId"]==home]
    kills=[p.get("kills") for p in team_players]
    kp=None
    if owner and len(kills)==5 and all(number(k) for k in kills) and sum(kills)>0 and number(owner.get("kills")) and number(owner.get("assists")):
        participation=(owner["kills"]+owner["assists"])/sum(kills)*100
        if participation<=100:kp=round(participation,1)
    return {"match_id":match_id,"source":source,"home_team_id":home,
            "role":role if role in VALID_ROLES else None,"player_found":bool(owner),
            "opponent_found":bool(opponent),"points":points,"checkpoint":checkpoint,
            "kill_participation":kp}
