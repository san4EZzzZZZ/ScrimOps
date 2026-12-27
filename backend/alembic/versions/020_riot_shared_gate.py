"""Shared database pacing between interactive API and worker.

Revision ID: 020_riot_shared_gate
Revises: 019_tournament_materials
"""
from alembic import op
import sqlalchemy as sa
revision="020_riot_shared_gate"
down_revision="019_tournament_materials"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("riot_shared_gate",sa.Column("id",sa.Integer(),primary_key=True),sa.Column("next_at",sa.Float(),nullable=False),sa.Column("cooldown_until",sa.Float(),nullable=False))

def downgrade():
    op.drop_table("riot_shared_gate")
