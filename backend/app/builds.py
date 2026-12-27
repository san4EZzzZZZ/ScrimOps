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


def summarize(matches:list[dict],champion:str,role:str):
    """One complete final item set per matching participant of each unique match."""
    seen=set();items=defaultdict(lambda:[0,0]);sets=defaultdict(lambda:[0,0]);observations=0;sample_matches=set()
    for match in matches:
        id=match.get("id")
        if not id or id in seen or match.get("queue_id")!=420 or (match.get("duration_seconds") or 0)<300:continue
        seen.add(id)
        for p in match.get("participants",[]):
            if not isinstance(p,dict) or str(p.get("champion","")).casefold()!=champion.casefold():continue
            if role!="ALL" and p.get("role")!=role:continue
            if not isinstance(p.get("win"),bool) or not isinstance(p.get("items"),list):continue
            # Final six equipment slots only; exclude the seventh (trinket).
            equipment=tuple(sorted({v for v in p["items"][:6] if isinstance(v,int) and not isinstance(v,bool) and v>0}))
            if not equipment:continue
            observations+=1;sample_matches.add(id)
            won=int(p["win"])
            sets[equipment][0]+=1;sets[equipment][1]+=won
            for item in equipment:
                items[item][0]+=1;items[item][1]+=won
    def stats(count,wins):
        return {"games":count,"wins":wins,"win_rate":round(wins/count*100,1),
                "share":round(count/observations*100,1)}
    return {"matches_analyzed":len(sample_matches),"observations":observations,
            "items":[{"item_id":item,**stats(*v)} for item,v in sorted(items.items(),key=lambda kv:(-kv[1][0],kv[0]))[:24]],
            "sets":[{"item_ids":list(key),**stats(*v)} for key,v in sorted(sets.items(),key=lambda kv:(-kv[1][0],kv[0]))[:8]]}
