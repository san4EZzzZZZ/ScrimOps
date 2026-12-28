"""Private ARAM-only discovery pool; preserve existing matches, snapshots and budgets."""
from alembic import op
from app.tier_store import ARAM_SEED_DDL

revision="025_aram_discovery"
down_revision="024_private_rank_links"
branch_labels=None
depends_on=None

def upgrade():
    for statement in ARAM_SEED_DDL:op.execute(statement)
    # Previously successful ARAM discovery is a useful starting signal.
    # No archived participant identities are read or restored.
    op.execute("""INSERT INTO collector_aram_seed(platform,puuid,last_discovery_at,next_check_at,empty_scans)
        SELECT platform,puuid,last_discovery_at,next_check_at,empty_scans
        FROM collector_mode_scan WHERE queue_id=450 AND empty_scans=0
        AND last_discovery_at IS NOT NULL ON CONFLICT DO NOTHING""")

def downgrade():
    # A downgrade stops using the new pool without destroying it.
    pass
