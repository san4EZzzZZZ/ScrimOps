"""Non-disclosing suppression fingerprints for verified Riot erasure requests."""
from alembic import op
import sqlalchemy as sa

revision = "021_riot_erasure_keys"
down_revision = "020_riot_shared_gate"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("riot_erasure_keys", sa.Column("digest", sa.String(64), primary_key=True))

def downgrade():
    op.drop_table("riot_erasure_keys")
