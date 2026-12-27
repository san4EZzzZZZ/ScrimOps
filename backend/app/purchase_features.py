"""Versioned descriptive purchase features, using official timeline events + patch item metadata.

This deliberately does not infer optimality or reconstruct automatic item transformations.
"""
from collections import Counter, defaultdict
from hashlib import sha256

PARSER_VERSION=1
START_WINDOW_MS=90_000


def sampled(match_id:str,percent:int)->bool:
    return int.from_bytes(sha256(match_id.encode()).digest()[:8],"big") % 100 < max(0,min(percent,100))


def positive(x):return isinstance(x,int) and not isinstance(x,bool) and x>0


def paid_item(item_id,items):
    m=items.get(str(item_id),{})
    if not isinstance(m,dict):return False
    gold=m.get('gold') or {};maps=m.get('maps') or {};tags=m.get('tags') or []
    return isinstance(gold,dict) and positive(gold.get('total')) and gold.get('purchasable') is True and maps.get('11') is True and 'Trinket' not in tags


def completed_item(item_id,items):
    if not paid_item(item_id,items):return False
    m=items[str(item_id)];tags=m.get('tags') or [];cost=m['gold']['total']
    if any(t in tags for t in ('Consumable','Trinket')):return False
    # Heuristic: completed purchasable equipment, exclude inexpensive starter items and components.
    if 'Boots' in tags:return cost>=900
    return cost>=1500 and not any(paid_item(v,items) for v in m.get('into',[]) or [])


def parse_timeline(info:dict,timeline:dict,items:dict):
    """One record per participant, never uses final inventory to guess a purchase order."""
    if not isinstance(info,dict) or not isinstance(timeline,dict) or not isinstance(items,dict) or not items:return []
    participants={p.get('participantId'):p for p in info.get('participants',[]) or [] if isinstance(p,dict) and positive(p.get('participantId')) and isinstance(p.get('championName'),str) and isinstance(p.get('win'),bool)}
    events=[]
    for frame in (timeline.get('info') or {}).get('frames',[]) or []:
        if not isinstance(frame,dict):continue
        for ev in frame.get('events',[]) or []:
            if isinstance(ev,dict) and isinstance(ev.get('timestamp'),int) and ev['timestamp']>=0:events.append(ev)
    if len(events)>30000:return []
    if not events:return []
    events.sort(key=lambda e:e['timestamp'])  # Python sort is stable for events in the same frame.
    start={pid:[] for pid in participants};sold={pid:Counter() for pid in participants};completed={pid:[] for pid in participants};skills={pid:[] for pid in participants}
    def remove_last(values,value):
        for i in range(len(values)-1,-1,-1):
            if values[i]==value:values.pop(i);return True
        return False
    for e in events:
        pid=e.get('participantId')
        if pid not in participants:continue
        kind=e.get('type');ts=e['timestamp'];item=e.get('itemId')
        if kind=='ITEM_PURCHASED' and positive(item):
            if ts<=START_WINDOW_MS and paid_item(item,items):start[pid].append(item)
            if completed_item(item,items):completed[pid].append(item)
        elif kind=='ITEM_SOLD' and positive(item) and ts<=START_WINDOW_MS:
            if remove_last(start[pid],item):sold[pid][item]+=1
        elif kind=='ITEM_UNDO':
            before=e.get('beforeId');after=e.get('afterId')
            if positive(before):
                remove_last(completed[pid],before)
                if ts<=START_WINDOW_MS:remove_last(start[pid],before)
            if ts<=START_WINDOW_MS and positive(after) and sold[pid][after]>0:
                sold[pid][after]-=1;start[pid].append(after)
        elif kind=='SKILL_LEVEL_UP' and e.get('levelUpType')=='NORMAL' and e.get('skillSlot') in (1,2,3,4):
            skills[pid].append(e['skillSlot'])
    return [{"champion":p['championName'],"role":p.get('teamPosition'),"win":p['win'],"starter":sorted(start[pid]) or None,
             "completed":list(dict.fromkeys(completed[pid]))[:6],"skills":skills[pid][:18]} for pid,p in participants.items()]


def aggregate_features(matches,champion,role):
    seen=set();starters=defaultdict(lambda:[0,0]);cores=defaultdict(lambda:[0,0]);skills=defaultdict(lambda:[0,0]);optional=defaultdict(lambda:defaultdict(lambda:defaultdict(lambda:[0,0])));optional_n=defaultdict(lambda:Counter());n_start=n_core=n_skill=n_matches=0
    for match_id,features in matches:
        if not match_id or match_id in seen or not isinstance(features,list):continue
        seen.add(match_id);found=False
        for f in features:
            if not isinstance(f,dict) or str(f.get('champion','')).casefold()!=champion.casefold() or (role!='ALL' and f.get('role')!=role) or not isinstance(f.get('win'),bool):continue
            found=True;win=int(f['win'])
            raw=f.get('starter')
            if isinstance(raw,list) and raw and all(positive(x) for x in raw):
                key=tuple(sorted(raw));n_start+=1;starters[key][0]+=1;starters[key][1]+=win
            raw=f.get('completed')
            if isinstance(raw,list) and len(raw)>=3 and all(positive(x) for x in raw):
                completed=list(dict.fromkeys(raw))
                if len(completed)>=3:
                    core=tuple(completed[:3]);n_core+=1;cores[core][0]+=1;cores[core][1]+=win
                    for j,item in enumerate(completed[3:6],4):optional_n[core][j]+=1;optional[core][j][item][0]+=1;optional[core][j][item][1]+=win
            raw=f.get('skills')
            if isinstance(raw,list) and len(raw)>=3 and all(x in (1,2,3,4) for x in raw):
                # compare the first six skill points only; no assumption about missing later events.
                if len(raw)>=6:
                    key=tuple(raw[:6]);n_skill+=1;skills[key][0]+=1;skills[key][1]+=win
        if found:n_matches+=1
    def stats(x,total):return {'games':x[0],'wins':x[1],'share':round(x[0]/total*100,1),'win_rate':round(x[1]/x[0]*100,1)}
    def ranked(values,count):return sorted(values.items(),key=lambda x:(-x[1][0],x[0]))[:count]
    return {'version':PARSER_VERSION,'timeline_matches':n_matches,'starter_observations':n_start,'core_observations':n_core,'skill_observations':n_skill,
            'starters':[{'item_ids':list(key),**stats(x,n_start)} for key,x in ranked(starters,8)],
            'cores':[{'item_ids':list(key),**stats(x,n_core),'optional':[{'slot':i,'observations':optional_n[key][i],'items':[{'item_id':item,**stats(v,optional_n[key][i])} for item,v in ranked(values,6)]} for i,values in sorted(optional[key].items())]} for key,x in ranked(cores,8)],
            'skill_orders':[{'slots':list(key),**stats(x,n_skill)} for key,x in ranked(skills,8)]}
