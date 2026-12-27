"""Private dispute case notes and evidence references.

Revision ID: 017_dispute_evidence
Revises: 016_challenges
"""
from alembic import op
import sqlalchemy as sa
revision="017_dispute_evidence"
down_revision="016_challenges"
branch_labels=None
depends_on=None
def upgrade():
    op.create_table("scrim_dispute_messages",sa.Column("id",sa.String(36),primary_key=True),sa.Column("scrim_id",sa.String(36),sa.ForeignKey("scrim_series.id",ondelete="CASCADE"),nullable=False),sa.Column("author_id",sa.String(36),sa.ForeignKey("scrim_users.id"),nullable=False),sa.Column("team_id",sa.String(36),sa.ForeignKey("scrim_teams.id"),nullable=True),sa.Column("kind",sa.String(16),nullable=False),sa.Column("note",sa.Text(),nullable=False),sa.Column("url",sa.String(500),nullable=False),sa.Column("created_at",sa.Integer(),nullable=False))
    op.create_index("ix_scrim_dispute_messages_scrim_id","scrim_dispute_messages",["scrim_id"])
def downgrade():
    op.drop_table("scrim_dispute_messages")
