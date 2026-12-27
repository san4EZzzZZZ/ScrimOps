"""Indexed match projection, official rank observations, durable match queue."""
from alembic import op
from app.tier_store import DDL

revision="022_tier_pipeline"
down_revision="021_riot_erasure_keys"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS collector_match_archive (
        platform TEXT NOT NULL, match_id TEXT NOT NULL, payload BYTEA NOT NULL, stats JSONB NOT NULL,
        collected_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(platform,match_id))""")
    for statement in DDL:op.execute(statement)
    op.execute("CREATE TABLE IF NOT EXISTS riot_region_gate (region VARCHAR(16) PRIMARY KEY,next_at DOUBLE PRECISION NOT NULL,cooldown_until DOUBLE PRECISION NOT NULL)")

def downgrade():
    for table in ("riot_region_gate","tier_dirty","tier_snapshot","tier_observation","tier_match","collector_rejected","collector_pending","collector_seed_cursor","collector_rank_snapshots"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
    op.execute("DROP INDEX IF EXISTS ix_collector_archive_patch")
    op.execute("DROP INDEX IF EXISTS ix_collector_archive_order")
