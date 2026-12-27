"""Per-member task reports and coach notes.

Revision ID: 013_team_coaching
Revises: 012_scrim_slots
"""
from alembic import op
import sqlalchemy as sa
revision="013_team_coaching"
down_revision="012_scrim_slots"
branch_labels=None
depends_on=None
def upgrade():
    op.create_table("scrim_team_training_reports",sa.Column("task_id",sa.String(36),sa.ForeignKey("scrim_team_training.id",ondelete="CASCADE"),primary_key=True),sa.Column("user_id",sa.String(36),sa.ForeignKey("scrim_users.id",ondelete="CASCADE"),primary_key=True),sa.Column("note",sa.Text(),nullable=False),sa.Column("updated_at",sa.Integer(),nullable=False))
    op.create_table("scrim_team_training_notes",sa.Column("id",sa.String(36),primary_key=True),sa.Column("team_id",sa.String(36),sa.ForeignKey("scrim_teams.id"),nullable=False),sa.Column("author_id",sa.String(36),sa.ForeignKey("scrim_users.id"),nullable=False),sa.Column("title",sa.String(100),nullable=False),sa.Column("note",sa.Text(),nullable=False),sa.Column("match_ref",sa.String(100),nullable=False),sa.Column("visible_to_team",sa.Boolean(),server_default=sa.false(),nullable=False),sa.Column("created_at",sa.Integer(),nullable=False),sa.Column("updated_at",sa.Integer(),nullable=False))
    op.create_index("ix_scrim_team_training_notes_team_id","scrim_team_training_notes",["team_id"])
def downgrade():
    op.drop_table("scrim_team_training_notes")
    op.drop_table("scrim_team_training_reports")
