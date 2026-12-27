"""Private tournament dispute materials.

Revision ID: 019_tournament_materials
Revises: 018_settings_support
"""
from alembic import op
import sqlalchemy as sa
revision="019_tournament_materials"
down_revision="018_settings_support"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("scrim_tournament_materials",sa.Column("id",sa.String(36),primary_key=True),sa.Column("match_id",sa.String(36),sa.ForeignKey("scrim_tournament_matches.id",ondelete="CASCADE"),nullable=False),sa.Column("author_id",sa.String(36),sa.ForeignKey("scrim_users.id"),nullable=False),sa.Column("team_id",sa.String(36),sa.ForeignKey("scrim_teams.id"),nullable=True),sa.Column("kind",sa.String(16),nullable=False),sa.Column("note",sa.Text(),nullable=False),sa.Column("url",sa.String(500),nullable=False),sa.Column("created_at",sa.Integer(),nullable=False))
    op.create_index("ix_scrim_tournament_materials_match_id","scrim_tournament_materials",["match_id"])

def downgrade():
    op.drop_table("scrim_tournament_materials")
