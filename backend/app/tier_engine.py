"""Private, reproducible tier calculation on observed ranked champion performances.

No player rating, targeted sample, or inference of unobserved rank.
"""
import math
from collections import defaultdict

ROLES=("TOP","JUNGLE","MIDDLE","BOTTOM","UTILITY")
RANKS=("IRON","BRONZE","SILVER","GOLD","PLATINUM","EMERALD","DIAMOND","MASTER","GRANDMASTER","CHALLENGER")
RANK_FILTERS=("ALL",*RANKS,"EMERALD_PLUS","DIAMOND_PLUS","MASTER_PLUS")
RANK_GROUPS={"EMERALD_PLUS":RANKS[5:],"DIAMOND_PLUS":RANKS[6:],"MASTER_PLUS":RANKS[7:]}
MIN_GAMES=80
RANK_WINDOW_MS=48*3600*1000
VERSION=3
MODES={"ranked":420,"aram":450,"aram_mayhem":2400}
QUEUES=tuple(MODES.values())
MODE_BY_QUEUE={value:key for key,value in MODES.items()}
UNRANKED_ROLE="ARAM"


def rank_members(rank):
    return RANK_GROUPS.get(rank,(rank,))


def ordered_patches(values,limit=4):
    known=sorted({v for v in values if v not in ("unknown","DEMO")},key=lambda p:tuple(map(int,p.split("."))),reverse=True)
    return known[:limit] if known else (["DEMO"] if "DEMO" in values else ["unknown"] if "unknown" in values else [])


def score_rows(rows, role="ALL", bans=None, ban_sample=0):
    """Rows: champion/role games and wins, from the exact selected sample.

    Pick rate uses the observed slots (not all ten participants per match).
    A modest prior restrains small samples, and uncertainty shrinks the
    conservative estimate. Absolute bands, no forced S distribution.
    """
    totals=defaultdict(lambda:[0,0])
    for r in rows:
        totals[r["role"]][0]+=int(r["games"])
        totals[r["role"]][1]+=int(r["wins"])
    ranked=[]
    for r in rows:
        n,w=int(r["games"]),int(r["wins"])
        if n<=0:continue
        slots,total_wins=totals[r["role"]]
        base=total_wins/slots
        # The role's observed baseline avoids treating a selectively observed rank
        # group as if its observed wins must be exactly 50%.
        prior=100
        posterior=(w+prior*base)/(n+prior)
        uncertainty=math.sqrt(max(0,posterior*(1-posterior))/(n+prior+1))
        effect=(posterior-base)*100
        lower=effect-.55*uncertainty*100
        upper=effect+.55*uncertainty*100
        # Do not let popularity or ban rates manufacture a top tier.
        tier=None
        if n>=MIN_GAMES and slots>=400:
            tier=("S" if lower>=1.5 and n>=250 else
                  "A" if lower>=.5 and n>=120 else
                  "D" if upper<=-2.0 and n>=150 else
                  "C" if upper<=-.8 else "B")
        if role!="ALL" and r["role"]!=role:continue
        br=None if not ban_sample or bans is None else round(100*bans.get(int(r["champion_id"]),0)/ban_sample,1)
        ranked.append({**r,"games":n,"wins":w,"win_rate":round(100*w/n,1),"pick_rate":round(100*n/slots,1),
                       "ban_rate":br,"tier":tier,"sample_status":"small" if tier is None else "rated",
                       "_order":effect})
    tier_order={"S":0,"A":1,"B":2,"C":3,"D":4,None:5}
    ranked.sort(key=lambda r:(tier_order[r["tier"]],-r["_order"],-r["games"],r["champion"],r["role"]))
    for r in ranked:r.pop("_order",None)
    return ranked


def demo_tier_rows(rank,queue_id=420):
    """Explicitly fictional aggregate counts for the review interface only."""
    pool={
      "TOP":[("Aatrox",266),("Garen",86),("Darius",122),("Fiora",114),("Ornn",516),("Jax",24),("Malphite",54),("Shen",98),("Camille",164),("Teemo",17)],
      "JUNGLE":[("LeeSin",64),("Vi",254),("Viego",234),("Amumu",32),("Kayn",141),("Nocturne",56),("KhaZix",121),("Graves",104),("Elise",60),("Nidalee",76)],
      "MIDDLE":[("Ahri",103),("Orianna",61),("Syndra",134),("Viktor",112),("Lux",99),("Annie",1),("Yasuo",157),("Zed",238),("Ryze",13),("Zilean",26)],
      "BOTTOM":[("Jinx",222),("Ezreal",81),("Ashe",22),("KaiSa",145),("Caitlyn",51),("Jhin",202),("Lucian",236),("Xayah",498),("Sivir",15),("KogMaw",96)],
      "UTILITY":[("Thresh",412),("Nautilus",111),("Leona",89),("Lulu",117),("Nami",267),("Braum",201),("Janna",40),("Rakan",497),("Zilean",26),("Sona",37)]
    }
    if queue_id!=420:
        # Only fictional fixtures; never claim an ARAM champion has a live rank.
        pool={UNRANKED_ROLE:list(dict.fromkeys(c for group in pool.values() for c in group))}
    rates=(.565,.548,.526,.511,.5,.49,.482,.47,.45,.44)
    factor=1 if rank=="ALL" else .45 if rank.endswith("_PLUS") else .23
    rows=[]
    shift=(0 if rank=="ALL" else RANK_FILTERS.index(rank)%len(rates))+{420:0,450:3,2400:6}[queue_id]
    for role,champions in pool.items():
        for i,(name,cid) in enumerate(champions):
            n=int((max(300,1800-i*25) if queue_id!=420 else 1800-i*105)*factor)
            if name=="Zilean":n=int(280*factor)
            p=rates[(i+shift)%len(rates)]
            rows.append({"champion":name,"champion_id":cid,"role":role,"games":n,"wins":round(n*p)})
    return rows
