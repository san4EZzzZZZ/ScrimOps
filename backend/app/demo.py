"""Deterministic, fictional LoL profiles. Only used with GAME_PROVIDER=demo.

No Riot API requests, actual identities, keys or production cache writes.
"""
from datetime import datetime, timezone
import os
from fastapi import HTTPException

PLAYERS = {
    "raven": {"game_name": "Raven", "tag_line": "RU1", "puuid": "demo-raven", "platform": "ru"},
    "iris": {"game_name": "Iris", "tag_line": "FOX", "puuid": "demo-iris", "platform": "ru"},
    "atlas": {"game_name": "Atlas", "tag_line": "NH1", "puuid": "demo-atlas", "platform": "ru"},
}
CHAMPIONS = [("Ahri",103),("Lux",99),("Orianna",61),("Syndra",134),("Viktor",112)]
OTHER_CHAMPIONS = [("Garen",86),("LeeSin",64),("Ezreal",81),("Leona",89),("Darius",122),
                   ("Vi",254),("Annie",1),("Ashe",22),("Nautilus",111)]
POSITIONS = ["TOP","JUNGLE","MIDDLE","BOTTOM","UTILITY"]
FIXTURE_TIME = int(datetime(2026,12,25,16,0,tzinfo=timezone.utc).timestamp()*1000)


def enabled() -> bool:
    return os.getenv("GAME_PROVIDER","riot").strip().lower()=="demo"


def player(name:str,tag:str,platform:str="ru"):
    result=PLAYERS.get(name.casefold())
    if not result or result["tag_line"].casefold()!=tag.casefold() or result["platform"]!=platform:
        raise HTTPException(404,"Демонстрационный игрок не найден. Попробуй Raven#RU1 на RU.")
    return dict(result)


def suggestions(query:str,platform:str):
    return [{k:p[k] for k in ("game_name","tag_line","platform")} for p in PLAYERS.values()
            if p["platform"]==platform and (p["game_name"]+"#"+p["tag_line"]).casefold().startswith(query.casefold())]


def matches(p:dict) -> list:
    result=[]
    for index in range(6):
        win=index not in (1,4)
        champ,cid=CHAMPIONS[index%len(CHAMPIONS)]
        owner={"game_name":p["game_name"],"tag_line":p["tag_line"],"puuid":p["puuid"],
               "team_id":100,"champion":champ,"champion_id":cid,"level":16,"role":"MIDDLE",
               "win":win,"kills":7+index,"deaths":3+index%4,"assists":8+index,
               "cs":192+index*7,"damage":20800+index*780,"vision":18+index,
               "gold":13000+index*150,"items":[6655,3020,4645,3157,3165,0,3364],
               "summoner_spells":[4,14],"perks":{"styles":[{"description":"primaryStyle","style":8100,"selections":[{"perk":v} for v in (8112,8139,8138,8135)]},{"description":"subStyle","style":8200,"selections":[{"perk":v} for v in (8226,8210)]}],"statPerks":{"offense":5008,"flex":5008,"defense":5001}}}
        participants=[owner]
        for j,(other,other_id) in enumerate(OTHER_CHAMPIONS):
            team=100 if j<4 else 200
            position=([0,1,3,4][j] if j<4 else j-4)
            participants.append({"game_name":f"Demo{j+1}","tag_line":"SAMPLE","puuid":f"demo-{index}-{j}",
                "team_id":team,"champion":other,"champion_id":other_id,"level":15,"role":POSITIONS[position],
                "win":win if team==100 else not win,"kills":3+j%5,"deaths":4+j%3,"assists":7+j,
                "cs":120+j*10,"damage":14000+j*1200,"vision":21+j,"gold":11000+j*400,
                "items":[0]*7,"summoner_spells":[4,7],"perks":None})
        result.append({"id":f"DEMO_{p['puuid']}_{index}",**{k:owner[k] for k in ("champion","champion_id","win","kills","deaths","assists","cs","damage","vision","gold","role")},
                       "queue_id":420 if index<5 else 450,"duration_seconds":1800+index*36,"started_at":FIXTURE_TIME-index*3600000*20,
                       "player_puuid":p["puuid"],"participants":participants,"bans":[11,7,55,157,91],"game_version":"DEMO"})
    return result


def profile(name:str,tag:str,platform:str,count:int)->dict:
    p=player(name,tag,platform)
    return {"game_name":p["game_name"],"tag_line":p["tag_line"],"platform":platform,
            "summoner_level":124,"profile_icon_id":29,"ranks":[{"queueType":"RANKED_SOLO_5x5","tier":"EMERALD","rank":"II",
            "leaguePoints":62,"wins":46,"losses":34}],"matches":matches(p)[:count],
            "updated_at":"2026-12-25T16:00:00+00:00","from_cache":False,"source":"demo"}


def timeline(match_id:str,player_puuid:str|None,platform:str):
    """Produce repeatable fictional frames from the demo scoreboard shape."""
    from app.analytics import make_timeline
    if platform!="ru":raise HTTPException(404,"Демо доступно на сервере RU")
    match=next((m for p in PLAYERS.values() for m in matches(p) if m["id"]==match_id),None)
    if not match:raise HTTPException(404,"Демонстрационный матч не найден")
    participants=[]
    for i,p in enumerate(match["participants"],1):
        participants.append({"participantId":i,"teamId":p["team_id"],"puuid":p["puuid"],
                             "teamPosition":p["role"],"kills":p["kills"],"assists":p["assists"]})
    if player_puuid and not any(p["puuid"]==player_puuid for p in participants):
        raise HTTPException(404,"Игрок не найден в этом матче")
    total_seconds=match["duration_seconds"]
    frames=[]
    for sec in sorted(set(range(0,total_seconds+1,60))|{total_seconds}):
        progress=sec/total_seconds
        data={}
        for i,p in enumerate(match["participants"],1):
            # A gentle deterministic tempo curve: demo gold ends at synthetic scoreboard total.
            team_bias=(1 if p["team_id"]==100 else -1)*(100 if match["win"] else -100)*4*progress*(1-progress)
            gold=max(500,int(500+(p["gold"]-500)*progress+team_bias))
            cs=int(p["cs"]*progress)
            data[str(i)]={"totalGold":gold,"minionsKilled":cs,"jungleMinionsKilled":0}
        frames.append({"timestamp":sec*1000,"participantFrames":data})
    return make_timeline(match_id,participants,frames,player_puuid,"demo")
