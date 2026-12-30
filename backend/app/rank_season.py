"""Conservative time boundary for the announced 2027 visible-rank reset.

Riot announced 6 January at 23:59 *server-local* for the 2026 season end,
with queues disabled temporarily. Exact 27.1 start was not announced when
this policy was prepared. Use a deliberately wide UTC exclusion window
across shards, not a purported precise server reset timestamp. Verify the
window against the 27.1 notes before treating it as final.
"""
from datetime import datetime, timezone

# https://www.leagueoflegends.com/en-us/news/game-updates/league-of-legends-patch-26-24-notes/
# https://www.leagueoflegends.com/en-us/news/dev/dev-ranked-rush/
RANK_RESET_GUARD_FROM = int(datetime(2027, 1, 6, tzinfo=timezone.utc).timestamp()*1000)
RANK_RESET_GUARD_UNTIL = int(datetime(2027, 1, 9, tzinfo=timezone.utc).timestamp()*1000)


def same_rank_season_sql(match_stamp: str, observation_stamp: str,
                         guard_from: int = RANK_RESET_GUARD_FROM,
                         guard_until: int = RANK_RESET_GUARD_UNTIL) -> str:
    """Internal SQL expressions only. Transition ranks are deliberately unknown.

    Both dates must be on the same side of the guard. Use this predicate
    for the candidate AND every competing candidate, including backfill.
    """
    return (
        f"(({match_stamp} < {guard_from} AND {observation_stamp} < {guard_from})"
        f" OR ({match_stamp} >= {guard_until} AND {observation_stamp} >= {guard_until}))"
    )
