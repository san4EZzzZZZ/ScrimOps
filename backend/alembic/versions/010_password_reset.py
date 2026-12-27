"""One-use password recovery token hashes.

Revision ID: 010_password_reset
Revises: 009_admin
"""
from alembic import op
import sqlalchemy as sa

revision="010_password_reset"
down_revision="009_admin"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("scrim_password_resets",sa.Column("user_id",sa.String(36),sa.ForeignKey("scrim_users.id",ondelete="CASCADE"),primary_key=True),sa.Column("token_hash",sa.String(64),nullable=False),sa.Column("expires_at",sa.Integer(),nullable=False))
    op.create_index("ix_scrim_password_resets_token_hash","scrim_password_resets",["token_hash"],unique=True)

def downgrade():
    op.drop_index("ix_scrim_password_resets_token_hash",table_name="scrim_password_resets")
    op.drop_table("scrim_password_resets")
