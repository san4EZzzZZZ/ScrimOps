"""Private personal challenges and friendly profile comparison.

Revision ID: 016_challenges
Revises: 015_tournament_workflow
"""
from alembic import op
import sqlalchemy as sa
revision="016_challenges"
down_revision="015_tournament_workflow"
branch_labels=None
depends_on=None
def user_col(name):return sa.Column(name,sa.String(36),sa.ForeignKey("scrim_users.id"),nullable=False)
def link_col(name):return sa.Column(name,sa.String(36),sa.ForeignKey("scrim_game_links.id",ondelete="SET NULL"),nullable=True)
def upgrade():
    op.create_table("scrim_personal_challenges",sa.Column("id",sa.String(36),primary_key=True),user_col("user_id"),link_col("link_id"),sa.Column("profile",sa.JSON(),nullable=False),sa.Column("template_id",sa.String(24),nullable=False),sa.Column("starts_at",sa.Integer(),nullable=False),sa.Column("ends_at",sa.Integer(),nullable=False),sa.Column("demo_mode",sa.Boolean(),nullable=False),sa.Column("status",sa.String(16),nullable=False),sa.Column("best_value",sa.Integer(),nullable=True),sa.Column("best_match_id",sa.String(100),nullable=True))
    op.create_index("ix_scrim_personal_challenges_user_id","scrim_personal_challenges",["user_id"])
    op.create_table("scrim_friendly_duels",sa.Column("id",sa.String(36),primary_key=True),user_col("inviter_id"),user_col("invitee_id"),link_col("link_a_id"),link_col("link_b_id"),sa.Column("profile_a",sa.JSON(),nullable=False),sa.Column("profile_b",sa.JSON(),nullable=True),sa.Column("template_id",sa.String(24),nullable=False),sa.Column("duration_days",sa.Integer(),nullable=False),sa.Column("created_at",sa.Integer(),nullable=False),sa.Column("invite_expires_at",sa.Integer(),nullable=False),sa.Column("starts_at",sa.Integer(),nullable=True),sa.Column("ends_at",sa.Integer(),nullable=True),sa.Column("demo_mode",sa.Boolean(),nullable=False),sa.Column("status",sa.String(16),nullable=False),sa.Column("a_best",sa.Integer(),nullable=True),sa.Column("b_best",sa.Integer(),nullable=True),sa.Column("a_match_id",sa.String(100),nullable=True),sa.Column("b_match_id",sa.String(100),nullable=True),sa.Column("winner_id",sa.String(36),sa.ForeignKey("scrim_users.id"),nullable=True))
    for c in ("inviter_id","invitee_id"):op.create_index("ix_scrim_friendly_duels_"+c,"scrim_friendly_duels",[c])
def downgrade():
    op.drop_table("scrim_friendly_duels")
    op.drop_table("scrim_personal_challenges")
