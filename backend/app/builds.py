"""Observed final equipment from stored public ranked matches.

The data do not describe item purchase order or prove an optimal build.
"""
from collections import defaultdict
import json
import zlib


def unpack_archive(payload: bytes):
    """Bound decompression so malformed data cannot allocate arbitrarily."""
    try:
        d=zlib.decompressobj()
        raw=d.decompress(payload,2*1024*1024)
        if not d.eof or d.unused_data:return None
        data=json.loads(raw)
        return data if isinstance(data,dict) else None
    except (zlib.error,ValueError,TypeError):
        return None


def _positive_id(value):
    return isinstance(value,int) and not isinstance(value,bool) and value>0

def rune_key(perks):
    if not isinstance(perks,dict) or not isinstance(perks.get("styles"),list):return None
    styles=perks["styles"]
    primary=next((x for x in styles if isinstance(x,dict) and x.get("description")=="primaryStyle"),None)
    secondary=next((x for x in styles if isinstance(x,dict) and x.get("description")=="subStyle"),None)
    if not primary or not secondary or not _positive_id(primary.get("style")) or not _positive_id(secondary.get("style")):return None
    def selections(s):
        raw=s.get("selections")
        return tuple(x.get("perk") for x in raw if isinstance(x,dict) and _positive_id(x.get("perk"))) if isinstance(raw,list) else ()
    a,b=selections(primary),selections(secondary)
    stat=perks.get("statPerks") or {}
    shards=tuple(stat.get(k) for k in ("offense","flex","defense")) if isinstance(stat,dict) else ()
    if len(a)!=4 or len(b)!=2 or len(shards)!=3 or not all(_positive_id(x) for x in shards):return None
    return (primary["style"],secondary["style"],a,b,shards)


ROLES={"TOP","JUNGLE","MIDDLE","BOTTOM","UTILITY"}


def opposing_champion(player,participants):
    """Only a unique enemy of the same official teamPosition; no guessed lane or side."""
    team=player.get("team_id");role=player.get("role")
    if team not in (100,200) or role not in ROLES:return None
    eligible=[p for p in participants if isinstance(p,dict) and p.get("role")==role and p.get("team_id") in (100,200)]
    allies=[p for p in eligible if p.get("team_id")==team]
    enemies=[p for p in eligible if p.get("team_id")!=team]
    if len(allies)!=1 or len(enemies)!=1:return None
    value=enemies[0].get("champion")
    return value if isinstance(value,str) and value else None


def matchup_timelines(matches,features,champion,role,opponent):
    """Filter only timelines with a corresponding stored match and validated opposing role."""
    if not opponent:return features
    observed=set();seen=set()
    for match in matches:
        if not isinstance(match,dict) or match.get("queue_id")!=420 or not isinstance(match.get("duration_seconds"),(int,float)) or match["duration_seconds"]<300:continue
        mid=match.get("id")
        if not mid or mid in seen:continue
        seen.add(mid)
        participants=match.get("participants") or []
        for p in participants:
            if not isinstance(p,dict) or str(p.get("champion","")).casefold()!=champion.casefold():continue
            if role!="ALL" and p.get("role")!=role:continue
            enemy=opposing_champion(p,participants)
            if enemy and enemy.casefold()==opponent.casefold():observed.add((match.get("id"),p.get("role")))
    return [(mid,[f for f in fs if isinstance(f,dict) and (mid,f.get("role")) in observed]) for mid,fs in features if isinstance(fs,list)]


def summarize(matches:list[dict],champion:str,role:str,opponent:str="",eligible_slots=None):
    """Deduplicate matches. Equipment, runes and spells use separate measured denominators."""
    seen=set();items=defaultdict(lambda:[0,0]);sets=defaultdict(lambda:[0,0]);runes=defaultdict(lambda:[0,0]);spells=defaultdict(lambda:[0,0]);observations=0;rune_observations=0;spell_observations=0;sample_matches=set();matchups=defaultdict(lambda:[0,0]);selected_games=selected_wins=0
    for match in matches:
        if not isinstance(match,dict):continue
        match_id=match.get("id");duration=match.get("duration_seconds")
        if not match_id or match_id in seen or match.get("queue_id")!=420 or not isinstance(duration,(int,float)) or duration<300:continue
        seen.add(match_id)
        for slot,p in enumerate(match.get("participants",[]) or []):
            if eligible_slots is not None and slot not in eligible_slots.get(match_id,set()):continue
            if not isinstance(p,dict) or str(p.get("champion","")).casefold()!=champion.casefold():continue
            if role!="ALL" and p.get("role")!=role:continue
            if not isinstance(p.get("win"),bool):continue
            won=int(p["win"])
            enemy=opposing_champion(p,match.get("participants",[]) or [])
            if enemy:
                matchups[enemy][0]+=1;matchups[enemy][1]+=won
            if opponent and (not enemy or enemy.casefold()!=opponent.casefold()):continue
            if enemy:selected_games+=1;selected_wins+=won
            if isinstance(p.get("items"),list):
                equipment=tuple(sorted({v for v in p["items"][:6] if _positive_id(v)}))
                if equipment:
                    observations+=1;sample_matches.add(match_id);sets[equipment][0]+=1;sets[equipment][1]+=won
                    for item in equipment:items[item][0]+=1;items[item][1]+=won
            r=rune_key(p.get("perks"))
            if r:
                rune_observations+=1;runes[r][0]+=1;runes[r][1]+=won
            raw=p.get("summoner_spells")
            if isinstance(raw,list) and len(raw)==2 and all(_positive_id(x) for x in raw) and raw[0]!=raw[1]:
                key=tuple(sorted(raw));spell_observations+=1;spells[key][0]+=1;spells[key][1]+=won
    def stats(count,wins,total):
        return {"games":count,"wins":wins,"win_rate":round(wins/count*100,1),"share":round(count/total*100,1)}
    def ranked(values,count):return sorted(values.items(),key=lambda kv:(-kv[1][0],kv[0]))[:count]
    return {"matchup_observations":selected_games,"matchup_win_rate":round(selected_wins/selected_games*100,1) if selected_games else None,"opponents":[{"champion":name,"games":v[0],"wins":v[1],"win_rate":round(v[1]/v[0]*100,1)} for name,v in ranked(matchups,30)],"matches_analyzed":len(sample_matches),"observations":observations,"rune_observations":rune_observations,"spell_observations":spell_observations,
        "items":[{"item_id":item,**stats(*v,observations)} for item,v in ranked(items,24)],
        "sets":[{"item_ids":list(key),**stats(*v,observations)} for key,v in ranked(sets,8)],
        "runes":[{"primary_style":key[0],"secondary_style":key[1],"primary_ids":list(key[2]),"secondary_ids":list(key[3]),"stat_ids":list(key[4]),**stats(*v,rune_observations)} for key,v in ranked(runes,8)],
        "spells":[{"spell_ids":list(key),**stats(*v,spell_observations)} for key,v in ranked(spells,8)]}
