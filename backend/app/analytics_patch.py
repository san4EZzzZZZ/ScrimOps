"""Normalize observed game versions; never infer a live patch from an old sample."""
import re

def normalize_patch(version):
    if version=="DEMO":return "DEMO"
    m=re.match(r"^([0-9]{1,4})[.]([0-9]{1,4})(?:[.]|$)",version) if isinstance(version,str) else None
    return f"{int(m.group(1))}.{int(m.group(2))}" if m else "unknown"

def choose_patch(versions,requested="auto"):
    unique={normalize_patch(v) for v in versions}
    known=sorted((v for v in unique if v not in ("unknown","DEMO")),key=lambda v:tuple(map(int,v.split("."))),reverse=True)
    available=known+(["DEMO"] if "DEMO" in unique else [])+(["unknown"] if "unknown" in unique else [])
    selected=available[0] if requested=="auto" and available else "unknown" if requested=="auto" else requested
    return selected,available

def sql_patch(expr):
    # Only called with internal SQL expressions, not user input. Match normalize_patch's numeric grammar.
    v=f"({expr}->>'game_version')"
    return f"CASE WHEN {v} = 'DEMO' THEN 'DEMO' WHEN {v} ~ '^[0-9]{{1,4}}[.][0-9]{{1,4}}([.]|$)' THEN split_part({v},'.',1)::int::text || '.' || split_part({v},'.',2)::int::text ELSE 'unknown' END"
