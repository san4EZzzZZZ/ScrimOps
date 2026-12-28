"""Anonymous 15-minute role advantage from sampled eligible ranked timelines."""
from alembic import op
from app.lane_metrics import LANE_DDL

revision="027_lane_metrics"
down_revision="026_arena_probe"
branch_labels=None
depends_on=None

def upgrade():
    for statement in LANE_DDL:op.execute(statement)
    # Force existing ranked snapshots to pick up the new optional fields without
    # discarding them or changing the tier scoring version.
    op.execute("""INSERT INTO tier_dirty(platform,patch)
        SELECT DISTINCT platform,patch FROM tier_match WHERE eligible AND queue_id=420
        ON CONFLICT DO NOTHING""")

def downgrade():
    # Keep collected research data; older workers ignore the new tables.
    pass
