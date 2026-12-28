"""Add bounded experimental public Arena discovery and anonymous placements."""
from alembic import op
from app.arena_discovery import ARENA_DDL
revision="026_arena_probe"
down_revision="025_aram_discovery"
branch_labels=None
depends_on=None

def upgrade():
    for statement in ARENA_DDL:op.execute(statement)

def downgrade():
    # Keep research data on rollback; prior workers ignore these tables.
    pass
