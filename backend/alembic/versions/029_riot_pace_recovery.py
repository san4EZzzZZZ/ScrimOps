"""Preserve learned limits while allowing slow recovery of additional backoff."""
from alembic import op

revision="029_riot_pace_recovery"
down_revision="028_riot_method_pace"
branch_labels=None
depends_on=None


def upgrade():
    op.execute("""ALTER TABLE riot_method_pace
        ADD COLUMN IF NOT EXISTS advertised_spacing DOUBLE PRECISION NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS clean_successes INTEGER NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS last_pressure_at DOUBLE PRECISION NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS last_recovery_at DOUBLE PRECISION NOT NULL DEFAULT 0""")
    # Old spacing was a mixture of header floors and adaptive penalty. Never
    # reset it to a faster value. Rows with no 429 retain that floor; limited
    # rows start a fresh quiet period and re-learn explicit headers.
    op.execute("""UPDATE riot_method_pace
        SET advertised_spacing=CASE WHEN limited=0 THEN GREATEST(advertised_spacing,spacing)
                                    ELSE advertised_spacing END,
            clean_successes=0,
            last_pressure_at=EXTRACT(EPOCH FROM clock_timestamp()),
            last_recovery_at=EXTRACT(EPOCH FROM clock_timestamp())""")


def downgrade():
    # Keep recovery telemetry and current conservative spacing on rollback.
    pass
