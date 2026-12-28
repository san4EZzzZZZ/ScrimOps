"""Conservative Riot deployment and public-match boundaries.

This is local enforcement, not a claim that Riot has approved the product.
"""
import os
import re
import ipaddress
from urllib.parse import urlparse

PUBLIC_QUEUES = frozenset({400, 420, 430, 440, 450, 490}) # Mayhem is intentionally private.


def public_match(info):
    return (
        isinstance(info, dict)
        and info.get("queueId") in PUBLIC_QUEUES
        and info.get("gameType", "MATCHED_GAME") == "MATCHED_GAME"
        and isinstance(info.get("gameDuration"), (int, float))
        and info["gameDuration"] > 0
    )


def public_record(match):
    return isinstance(match, dict) and match.get("queue_id") in PUBLIC_QUEUES and match.get("game_type", "MATCHED_GAME") == "MATCHED_GAME"


def visible_identity(participant):
    return all(isinstance(participant.get(k), str) and participant[k].strip()
               for k in ("riotIdGameName", "riotIdTagline"))


def stored_identity_visible(participant):
    """An explicit hidden flag overrides historic names; unknown is not consent."""
    flag=participant.get("identity_visible")
    if flag is not None:
        return flag is True
    return all(isinstance(participant.get(k),str) and participant[k].strip()
               for k in ("game_name","tag_line"))


def loopback_host(host):
    if not host:return False
    if host.lower()=="localhost":return True
    try:return ipaddress.ip_address(host).is_loopback
    except ValueError:return False


def local_personal_request(headers):
    """Defense in depth for the supported loopback Docker configuration.

    Host headers do not authenticate a user. Do not expose these containers or
    put a public reverse proxy in front of this deployment.
    """
    host=headers.get("host","")
    try:
        # Docker Vite proxies to api:8000, not the public internet.
        parsed=urlparse("//"+host)
        if parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
            return False
        if not (loopback_host(parsed.hostname) or parsed.hostname=="api"):return False
        origin=headers.get("origin","")
        if origin:
            parsed=urlparse(origin)
            if parsed.scheme not in ("http","https") or not loopback_host(parsed.hostname) or parsed.username or parsed.password:
                return False
        # Reject unsolicited forwarding; supported local Vite proxy adds none.
        if any(headers.get(key) for key in ("forwarded","x-forwarded-host","x-forwarded-for","x-real-ip")):
            return False
        if headers.get("sec-fetch-site","").lower()=="cross-site":return False
    except (ValueError,TypeError):
        return False
    return True


def personal_local_only():
    return (os.getenv("GAME_PROVIDER","riot").strip().lower()=="riot"
            and os.getenv("RIOT_KEY_KIND","development").strip().lower()=="personal")


def public_profile(profile):
    """Apply the same restriction to pre-existing cache rows; don't expose hidden IDs."""
    matches = []
    for match in profile.get("matches", []):
        if not public_record(match):
            continue
        owner = match.get("player_puuid")
        participants = match.get("participants") or []
        shown=stored_identity_visible
        if participants and not any(p.get("puuid") == owner and shown(p) for p in participants):
            continue
        visible = []
        for participant in participants:
            p = dict(participant)
            # Match-V5 identifiers are historical. Never publish historic Riot IDs.
            p["game_name"] = p["tag_line"] = None
            if p.get("puuid") != owner or not shown(participant):
                p["puuid"] = None
            visible.append(p)
        matches.append({**match, "participants": visible} if participants else dict(match))
    return {**profile, "matches": matches}


def legal_details():
    return {
        "controller": os.getenv("DATA_CONTROLLER", "").strip(),
        "contact": os.getenv("PRIVACY_CONTACT", "").strip(),
        "deployment": os.getenv("SCRIMOPS_ACCESS", "private").strip().lower(),
        "provider": os.getenv("GAME_PROVIDER", "riot").strip().lower(),
    }


def deployment_errors():
    cfg = legal_details()
    if cfg["provider"] not in ("demo", "riot") or cfg["deployment"] not in ("private", "public"):
        return ["Invalid deployment or provider"]
    if cfg["provider"] == "riot" and os.getenv("RIOT_PROCESSING_DISABLED") == "1":
        return ["Riot processing disabled"]
    if cfg["provider"]=="riot" and os.getenv("RIOT_KEY_KIND","development") not in ("development","personal","production"):
        return ["Invalid Riot key type"]
    if personal_local_only():
        try:
            base=urlparse(os.getenv("PUBLIC_BASE_URL","http://localhost:5173"))
            if cfg["deployment"]!="private" or base.scheme not in ("http","https") or not loopback_host(base.hostname) or base.username or base.password:
                return ["Personal key requires private loopback deployment"]
        except ValueError:return ["Invalid private base URL"]
    if cfg["deployment"] != "public":
        return []
    if cfg["provider"] == "demo":
        # The public demo must use a separate database with only consenting/synthetic data.
        return [] if os.getenv("PUBLIC_DEMO_ISOLATED") == "1" else ["Isolated demo database required"]
    failures = []
    if os.getenv("RIOT_KEY_KIND", "development") != "production" or os.getenv("RIOT_PRODUCT_APPROVED") != "1":
        failures.append("Riot production approval required")
    if not os.getenv("RIOT_API_KEY", "").strip():
        failures.append("Production key required")
    base = urlparse(os.getenv("PUBLIC_BASE_URL", ""))
    if base.scheme != "https" or not base.hostname or base.username or base.password or os.getenv("COOKIE_SECURE") != "1":
        failures.append("HTTPS and secure cookies required")
    if not cfg["controller"] or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", cfg["contact"]):
        failures.append("Data controller and privacy contact required")
    return failures
