"""Repair near-reset links if deployed after the 2027 transition.

Only derived Ranked rank classifications are affected, never match archives,
observations of wins/roles, ARAM, lane measurements, or pacing counters.
"""
from alembic import op
from sqlalchemy import text
from app.rank_season import same_rank_season_sql
from app.tier_engine import RANK_WINDOW_MS

revision="030_rank_season_guard"
down_revision="029_riot_pace_recovery"
branch_labels=None
depends_on=None

# Freeze this migration even if a future version updates the runtime guard.
RANK_RESET_GUARD_FROM=1799193600000
RANK_RESET_GUARD_UNTIL=1799452800000


def upgrade():
    db=op.get_bind()
    # Restrict to matches that could have been attributed across the
    # ambiguous transition. No work on historical December samples.
    changed=db.execute(text(f"""WITH candidates AS (
        SELECT o.platform,o.match_id,o.slot,m.patch,r.tier,
               abs(r.observed_at-m.started_at) AS distance
        FROM tier_observation o
        JOIN tier_match m USING(platform,match_id)
        LEFT JOIN LATERAL (
          SELECT tier,observed_at FROM collector_rank_snapshots r
          WHERE r.platform=o.platform AND r.puuid=o.puuid
            AND r.observed_at BETWEEN m.started_at-:window AND m.started_at+:window
            AND {same_rank_season_sql("m.started_at","r.observed_at",RANK_RESET_GUARD_FROM,RANK_RESET_GUARD_UNTIL)}
          ORDER BY abs(r.observed_at-m.started_at),r.observed_at LIMIT 1
        ) r ON true
        WHERE m.queue_id=420 AND m.eligible AND o.puuid IS NOT NULL
          AND m.started_at>=:lo AND m.started_at<:hi
    ), repaired AS (
        UPDATE tier_observation o SET ranked_tier=c.tier,rank_distance=c.distance
        FROM candidates c
        WHERE (o.platform,o.match_id,o.slot)=(c.platform,c.match_id,c.slot)
          AND (o.ranked_tier,o.rank_distance) IS DISTINCT FROM (c.tier,c.distance)
        RETURNING c.platform,c.patch
    ) SELECT DISTINCT platform,patch FROM repaired"""),
      {"window":RANK_WINDOW_MS,
       "lo":RANK_RESET_GUARD_FROM-RANK_WINDOW_MS,
       "hi":RANK_RESET_GUARD_UNTIL+RANK_WINDOW_MS}).all()
    for platform,patch in changed:
        params={"p":platform,"patch":patch}
        db.execute(text("""INSERT INTO tier_dirty(platform,patch) VALUES (:p,:patch)
          ON CONFLICT(platform,patch) DO NOTHING"""),params)
        # ALL does not depend on inferred rank. Invalidate only rank-filtered
        # materialized responses until the worker refreshes the dirty patch.
        db.execute(text("""DELETE FROM tier_snapshot WHERE platform=:p AND patch=:patch
          AND queue_id=420 AND rank_filter<>'ALL'"""),params)


def downgrade():
    # A previous false rank classification must not be reconstructed.
    pass
