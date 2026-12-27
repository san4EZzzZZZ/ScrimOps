"""Tournament captain reports and organizer decisions.

Revision ID: 006_cup_reports
Revises: 005_admission
"""
from alembic import op
import sqlalchemy as sa
revision = "006_cup_reports"
down_revision = "005_admission"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("scrim_tournament_matches",sa.Column("decision_note",sa.Text(),server_default="",nullable=False))
    if op.get_bind().dialect.name == "sqlite":
        op.execute("ALTER TABLE scrim_tournament_matches ADD COLUMN decided_by VARCHAR(36) REFERENCES scrim_users(id)")
    else:
        op.add_column("scrim_tournament_matches",sa.Column("decided_by",sa.String(36),nullable=True))
        op.create_foreign_key("fk_tournament_decided_by","scrim_tournament_matches","scrim_users",["decided_by"],["id"])
    op.add_column("scrim_tournament_matches",sa.Column("decided_at",sa.Integer(),nullable=True))
    op.create_table("scrim_tournament_reports",
        sa.Column("match_id",sa.String(36),sa.ForeignKey("scrim_tournament_matches.id"),nullable=False),
        sa.Column("team_id",sa.String(36),sa.ForeignKey("scrim_teams.id"),nullable=False),
        sa.Column("wins_a",sa.Integer(),nullable=False),
        sa.Column("wins_b",sa.Integer(),nullable=False),
        sa.Column("note",sa.Text(),nullable=False),
        sa.Column("created_at",sa.Integer(),nullable=False),
        sa.PrimaryKeyConstraint("match_id","team_id"))


def downgrade():
    op.drop_table("scrim_tournament_reports")
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint("fk_tournament_decided_by","scrim_tournament_matches",type_="foreignkey")
    op.drop_column("scrim_tournament_matches","decided_at")
    op.drop_column("scrim_tournament_matches","decided_by")
    op.drop_column("scrim_tournament_matches","decision_note")
