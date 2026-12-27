"""Notification preferences and private local support tickets.

Revision ID: 018_settings_support
Revises: 017_dispute_evidence
"""
from alembic import op
import sqlalchemy as sa
revision="018_settings_support"
down_revision="017_dispute_evidence"
branch_labels=None
depends_on=None
def upgrade():
    op.create_table("scrim_user_preferences",sa.Column("user_id",sa.String(36),sa.ForeignKey("scrim_users.id",ondelete="CASCADE"),primary_key=True),*[sa.Column(k,sa.Boolean(),server_default=sa.true(),nullable=False) for k in ("team","scrim","tournament","training")])
    op.create_table("scrim_support_tickets",sa.Column("id",sa.String(36),primary_key=True),sa.Column("user_id",sa.String(36),sa.ForeignKey("scrim_users.id",ondelete="CASCADE"),nullable=False),sa.Column("category",sa.String(16),nullable=False),sa.Column("subject",sa.String(100),nullable=False),sa.Column("body",sa.Text(),nullable=False),sa.Column("status",sa.String(16),nullable=False),sa.Column("response",sa.Text(),nullable=False),sa.Column("created_at",sa.Integer(),nullable=False),sa.Column("resolved_at",sa.Integer(),nullable=True))
    op.create_index("ix_scrim_support_tickets_user_id","scrim_support_tickets",["user_id"])
def downgrade():
    op.drop_table("scrim_support_tickets")
    op.drop_table("scrim_user_preferences")
