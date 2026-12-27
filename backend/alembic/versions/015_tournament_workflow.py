"""Draft, registration control, rules, seeding and round schedule.

Revision ID: 015_tournament_workflow
Revises: 014_practice_queue
"""
from alembic import op
import sqlalchemy as sa
revision="015_tournament_workflow"
down_revision="014_practice_queue"
branch_labels=None
depends_on=None
def upgrade():
    op.add_column("scrim_tournaments",sa.Column("rules",sa.Text(),server_default="",nullable=False))
    op.add_column("scrim_tournaments",sa.Column("registration_deadline",sa.Integer(),nullable=True))
    op.add_column("scrim_tournaments",sa.Column("seed_order",sa.JSON(),server_default="[]",nullable=False))
    op.add_column("scrim_tournament_matches",sa.Column("scheduled_at",sa.Integer(),nullable=True))
def downgrade():
    op.drop_column("scrim_tournament_matches","scheduled_at")
    op.drop_column("scrim_tournaments","seed_order")
    op.drop_column("scrim_tournaments","registration_deadline")
    op.drop_column("scrim_tournaments","rules")
