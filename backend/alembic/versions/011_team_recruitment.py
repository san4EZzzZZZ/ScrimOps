"""Recruitment metadata and open/closed state.

Revision ID: 011_team_recruitment
Revises: 010_password_reset
"""
from alembic import op
import sqlalchemy as sa
revision="011_team_recruitment"
down_revision="010_password_reset"
branch_labels=None
depends_on=None
def upgrade():
    op.add_column("scrim_teams",sa.Column("rank_requirement",sa.String(32),server_default="",nullable=False))
    op.add_column("scrim_teams",sa.Column("availability",sa.String(120),server_default="",nullable=False))
    op.add_column("scrim_teams",sa.Column("recruiting",sa.Boolean(),server_default=sa.true(),nullable=False))
def downgrade():
    op.drop_column("scrim_teams","recruiting")
    op.drop_column("scrim_teams","availability")
    op.drop_column("scrim_teams","rank_requirement")
