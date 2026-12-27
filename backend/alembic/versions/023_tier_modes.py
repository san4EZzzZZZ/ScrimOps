"""Separate ranked, ARAM and ARAM Mayhem projections and snapshots."""
from alembic import op
from app.tier_store import MODE_DDL

revision="023_tier_modes"
down_revision="022_tier_pipeline"
branch_labels=None
depends_on=None

def upgrade():
    # Collector tables may not yet exist on a fresh install.
    op.execute("""CREATE TABLE IF NOT EXISTS collector_queue (
        platform TEXT NOT NULL, puuid TEXT NOT NULL, processed_at TIMESTAMPTZ,
        added_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(platform,puuid))""")
    for statement in MODE_DDL:op.execute(statement)
    # Previously ignored non-ranked archives become eligible for bounded backfill.
    op.execute("""DELETE FROM tier_match m USING collector_match_archive a
        WHERE m.platform=a.platform AND m.match_id=a.match_id AND NOT m.eligible
        AND a.stats->>'queue_id' IN ('450','2400')""")

def downgrade():
    op.execute("DELETE FROM tier_match WHERE queue_id<>420")
    op.execute("DELETE FROM tier_snapshot WHERE queue_id<>420")
    op.execute("DELETE FROM collector_pending WHERE queue_id<>420")
    op.execute("DROP TABLE IF EXISTS collector_mode_scan")
    op.execute("DROP INDEX IF EXISTS ix_tier_match_mode_patch")
    op.execute("DROP INDEX IF EXISTS ix_pending_mode_order")
    op.execute("ALTER TABLE tier_snapshot DROP CONSTRAINT tier_snapshot_pkey")
    op.execute("ALTER TABLE tier_snapshot DROP COLUMN queue_id")
    op.execute("ALTER TABLE tier_snapshot ADD PRIMARY KEY(platform,patch,rank_filter)")
    op.execute("ALTER TABLE tier_match DROP COLUMN queue_id")
    op.execute("ALTER TABLE collector_pending DROP COLUMN queue_id")
