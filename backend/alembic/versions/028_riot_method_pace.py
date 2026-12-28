"""Conservative learned Riot application/endpoint pacing and diagnostics."""
from alembic import op

revision="028_riot_method_pace"
down_revision="027_lane_metrics"
branch_labels=None
depends_on=None


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS riot_method_pace (
        region VARCHAR(16) NOT NULL, method VARCHAR(32) NOT NULL,
        spacing DOUBLE PRECISION NOT NULL DEFAULT 0, last_at DOUBLE PRECISION NOT NULL DEFAULT 0,
        responses INTEGER NOT NULL DEFAULT 0, limited INTEGER NOT NULL DEFAULT 0,
        last_limit_type VARCHAR(16), retry_after INTEGER, PRIMARY KEY(region,method))""")


def downgrade():
    # Keep learned limits across rollbacks: legacy worker ignores this table.
    pass
