"""Neutral practice queue without skill ranking.

Revision ID: 014_practice_queue
Revises: 013_team_coaching
"""
from alembic import op
import sqlalchemy as sa
revision="014_practice_queue"
down_revision="013_team_coaching"
branch_labels=None
depends_on=None
def upgrade():
    op.create_table("scrim_practice_queue",sa.Column("team_id",sa.String(36),sa.ForeignKey("scrim_teams.id",ondelete="CASCADE"),primary_key=True),sa.Column("run_id",sa.String(36),unique=True,nullable=False),sa.Column("created_by",sa.String(36),sa.ForeignKey("scrim_users.id"),nullable=False),sa.Column("preferred_start",sa.Integer(),nullable=False),sa.Column("duration_minutes",sa.Integer(),nullable=False),sa.Column("best_of",sa.Integer(),nullable=False),sa.Column("status",sa.String(16),nullable=False),sa.Column("expires_at",sa.Integer(),nullable=False),sa.Column("pair_id",sa.String(36),nullable=True),sa.Column("peer_team_id",sa.String(36),sa.ForeignKey("scrim_teams.id"),nullable=True),sa.Column("matched_start",sa.Integer(),nullable=True),sa.Column("ready",sa.Boolean(),nullable=False),sa.Column("scrim_id",sa.String(36),sa.ForeignKey("scrim_series.id"),nullable=True),sa.Column("updated_at",sa.Integer(),nullable=False))
    for c in ("status","pair_id"):op.create_index("ix_scrim_practice_queue_"+c,"scrim_practice_queue",[c])
def downgrade():
    op.drop_table("scrim_practice_queue")
