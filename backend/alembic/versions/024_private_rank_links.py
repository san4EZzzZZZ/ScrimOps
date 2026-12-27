"""Remove rank correlation for hidden/unknown identities, preserve erasure archive."""
from alembic import op
from sqlalchemy import text
from app.builds import unpack_archive
from app.riot_policy import stored_identity_visible

revision="024_private_rank_links"
down_revision="023_tier_modes"
branch_labels=None
depends_on=None

def upgrade():
    db=op.get_bind()
    affected=set()
    # ARAM needs no identity linkage at all. The canonical archive remains available
    # for verified erasure; the projection exposes only anonymous champion statistics.
    affected.update(db.execute(text("""UPDATE tier_observation o
        SET puuid=NULL,ranked_tier=NULL,rank_distance=NULL FROM tier_match m
        WHERE o.platform=m.platform AND o.match_id=m.match_id AND m.queue_id<>420
        AND (o.puuid IS NOT NULL OR o.ranked_tier IS NOT NULL) RETURNING o.platform""")).scalars())
    platform,mid="",""
    while True:
        rows=db.execute(text("""SELECT a.platform,a.match_id,a.payload FROM collector_match_archive a
            JOIN tier_match m USING(platform,match_id)
            WHERE m.queue_id=420 AND (a.platform,a.match_id)>(:platform,:mid)
            AND EXISTS(SELECT 1 FROM tier_observation o WHERE o.platform=a.platform AND o.match_id=a.match_id AND o.puuid IS NOT NULL)
            ORDER BY a.platform,a.match_id LIMIT 250"""),{"platform":platform,"mid":mid}).mappings().all()
        if not rows:break
        for row in rows:
            platform,mid=row["platform"],row["match_id"]
            match=unpack_archive(bytes(row["payload"])) or {}
            players=match.get("participants") or []
            hidden=[slot for slot in range(10) if slot>=len(players) or not isinstance(players[slot],dict) or not stored_identity_visible(players[slot])]
            if hidden:
                changed=db.execute(text("""UPDATE tier_observation SET puuid=NULL,ranked_tier=NULL,rank_distance=NULL
                    WHERE platform=:platform AND match_id=:mid AND slot=ANY(CAST(:slots AS integer[]))
                    AND (puuid IS NOT NULL OR ranked_tier IS NOT NULL)"""),{"platform":platform,"mid":mid,"slots":hidden})
                if changed.rowcount:affected.add(platform)
    for p in affected:db.execute(text("DELETE FROM tier_snapshot WHERE platform=:p"),{"p":p})

def downgrade():
    # Deliberately do not restore private identity links. Rebuild only from
    # appropriately visible facts if a later release explicitly requires them.
    pass
