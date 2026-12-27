"""Advertised scrim availability slots.

Revision ID: 012_scrim_slots
Revises: 011_team_recruitment
"""
from alembic import op
import sqlalchemy as sa
revision="012_scrim_slots"
down_revision="011_team_recruitment"
branch_labels=None
depends_on=None
def upgrade():
    op.create_table("scrim_availability_slots",sa.Column("id",sa.String(36),primary_key=True),sa.Column("team_id",sa.String(36),sa.ForeignKey("scrim_teams.id"),nullable=False),sa.Column("created_by",sa.String(36),sa.ForeignKey("scrim_users.id"),nullable=False),sa.Column("starts_at",sa.Integer(),nullable=False),sa.Column("duration_minutes",sa.Integer(),nullable=False),sa.Column("best_of",sa.Integer(),nullable=False),sa.Column("status",sa.String(16),nullable=False),sa.Column("scrim_id",sa.String(36),sa.ForeignKey("scrim_series.id"),unique=True,nullable=True),sa.Column("created_at",sa.Integer(),nullable=False),sa.CheckConstraint("best_of IN (1,3,5)",name="ck_slot_best_of"),sa.CheckConstraint("duration_minutes BETWEEN 30 AND 480",name="ck_slot_duration"))
    for c in ("team_id","status","starts_at"):op.create_index("ix_scrim_availability_slots_"+c,"scrim_availability_slots",[c])
def downgrade():
    op.drop_table("scrim_availability_slots")
