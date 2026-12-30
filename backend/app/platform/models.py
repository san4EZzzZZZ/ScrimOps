from __future__ import annotations

import time
from uuid import uuid4
from sqlalchemy import Boolean, ForeignKey, Float, Integer, String, Text, UniqueConstraint, CheckConstraint, JSON, true, false
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def uid() -> str:
    return str(uuid4())


def now() -> int:
    return int(time.time())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "scrim_users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    handle: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(32))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean,default=False,server_default=false())
    created_at: Mapped[int] = mapped_column(default=now)


class Session(Base):
    __tablename__ = "scrim_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id", ondelete="CASCADE"), index=True)
    csrf: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[int]


class PasswordReset(Base):
    __tablename__ = "scrim_password_resets"
    user_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id", ondelete="CASCADE"), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[int]


class Listing(Base):
    __tablename__ = "scrim_player_listings"
    user_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id", ondelete="CASCADE"), primary_key=True)
    platform: Mapped[str] = mapped_column(String(8), index=True)
    position: Mapped[str] = mapped_column(String(12), index=True)
    rank: Mapped[str] = mapped_column(String(32), default="")
    availability: Mapped[str] = mapped_column(String(120), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    riot_id: Mapped[str] = mapped_column(String(64), default="")
    published: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[int] = mapped_column(default=now, onupdate=now)


class Team(Base):
    __tablename__ = "scrim_teams"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    slug: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(40))
    platform: Mapped[str] = mapped_column(String(8), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    rank_requirement: Mapped[str] = mapped_column(String(32),default="",server_default="")
    availability: Mapped[str] = mapped_column(String(120),default="",server_default="")
    recruiting: Mapped[bool] = mapped_column(Boolean,default=True,server_default=true())
    captain_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id"), index=True)
    created_at: Mapped[int] = mapped_column(default=now)


class Membership(Base):
    __tablename__ = "scrim_memberships"
    __table_args__ = (UniqueConstraint("team_id", "position", name="uq_scrim_team_position"),)
    team_id: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id"), primary_key=True)
    position: Mapped[str] = mapped_column(String(12))
    role: Mapped[str] = mapped_column(String(12), default="member")
    joined_at: Mapped[int] = mapped_column(default=now)


class Invitation(Base):
    __tablename__ = "scrim_invitations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    team_id: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id"), index=True)
    position: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[int] = mapped_column(default=now)
    expires_at: Mapped[int]


class Scrim(Base):
    __tablename__ = "scrim_series"
    __table_args__ = (
        CheckConstraint("team_a_id <> team_b_id", name="ck_scrim_distinct_teams"),
        CheckConstraint("best_of IN (1,3,5)", name="ck_scrim_best_of"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    team_a_id: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id"), index=True)
    team_b_id: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    best_of: Mapped[int]
    starts_at: Mapped[int]
    duration_minutes: Mapped[int]
    proposed_by: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id"))
    version: Mapped[int] = mapped_column(default=1)
    score_a: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score_b: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancellation_reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(default=now)


class ScrimSlot(Base):
    __tablename__="scrim_availability_slots"
    __table_args__=(CheckConstraint("best_of IN (1,3,5)",name="ck_slot_best_of"),CheckConstraint("duration_minutes BETWEEN 30 AND 480",name="ck_slot_duration"))
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    team_id: Mapped[str]=mapped_column(ForeignKey("scrim_teams.id"),index=True)
    created_by: Mapped[str]=mapped_column(ForeignKey("scrim_users.id"))
    starts_at: Mapped[int]=mapped_column(index=True)
    duration_minutes: Mapped[int]
    best_of: Mapped[int]
    status: Mapped[str]=mapped_column(String(16),default="open",index=True)
    scrim_id: Mapped[str|None]=mapped_column(ForeignKey("scrim_series.id"),nullable=True,unique=True)
    created_at: Mapped[int]=mapped_column(default=now)


class PracticeQueueEntry(Base):
    __tablename__="scrim_practice_queue"
    team_id: Mapped[str]=mapped_column(ForeignKey("scrim_teams.id",ondelete="CASCADE"),primary_key=True)
    run_id: Mapped[str]=mapped_column(String(36),unique=True)
    created_by: Mapped[str]=mapped_column(ForeignKey("scrim_users.id"))
    preferred_start: Mapped[int]
    duration_minutes: Mapped[int]
    best_of: Mapped[int]
    status: Mapped[str]=mapped_column(String(16),index=True)
    expires_at: Mapped[int]
    pair_id: Mapped[str|None]=mapped_column(String(36),nullable=True,index=True)
    peer_team_id: Mapped[str|None]=mapped_column(ForeignKey("scrim_teams.id"),nullable=True)
    matched_start: Mapped[int|None]=mapped_column(nullable=True)
    ready: Mapped[bool]=mapped_column(Boolean,default=False)
    scrim_id: Mapped[str|None]=mapped_column(ForeignKey("scrim_series.id"),nullable=True)
    updated_at: Mapped[int]=mapped_column(default=now,onupdate=now)


class Proposal(Base):
    __tablename__ = "scrim_proposals"
    scrim_id: Mapped[str] = mapped_column(ForeignKey("scrim_series.id"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id"))
    starts_at: Mapped[int]
    duration_minutes: Mapped[int]
    created_at: Mapped[int] = mapped_column(default=now)


class Report(Base):
    __tablename__ = "scrim_score_reports"
    scrim_id: Mapped[str] = mapped_column(ForeignKey("scrim_series.id"), primary_key=True)
    team_id: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id"), primary_key=True)
    wins_a: Mapped[int]
    wins_b: Mapped[int]
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(default=now)


class Notification(Base):
    __tablename__ = "scrim_notifications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id"), index=True)
    text: Mapped[str] = mapped_column(String(240))
    target: Mapped[str] = mapped_column(String(60))
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[int] = mapped_column(default=now)


class Tournament(Base):
    __tablename__ = "scrim_tournaments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(64))
    platform: Mapped[str] = mapped_column(String(8))
    description: Mapped[str] = mapped_column(Text, default="")
    organizer_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id"), index=True)
    starts_at: Mapped[int]
    capacity: Mapped[int]
    best_of: Mapped[int]
    status: Mapped[str] = mapped_column(String(16), default="registration")
    demo_mode: Mapped[bool] = mapped_column(Boolean, default=False, server_default=true())
    rules: Mapped[str] = mapped_column(Text,default="",server_default="")
    registration_deadline: Mapped[int|None] = mapped_column(nullable=True)
    seed_order: Mapped[list] = mapped_column(JSON,default=list,server_default="[]")
    created_at: Mapped[int] = mapped_column(default=now)


class Entry(Base):
    __tablename__ = "scrim_tournament_entries"
    tournament_id: Mapped[str] = mapped_column(ForeignKey("scrim_tournaments.id"), primary_key=True)
    team_id: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", server_default="admitted")
    decision_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    roster_snapshot: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    created_at: Mapped[int] = mapped_column(default=now)


class TournamentMatch(Base):
    __tablename__ = "scrim_tournament_matches"
    __table_args__ = (UniqueConstraint("tournament_id", "round_number", "slot", name="uq_scrim_bracket_slot"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tournament_id: Mapped[str] = mapped_column(ForeignKey("scrim_tournaments.id"), index=True)
    round_number: Mapped[int]
    slot: Mapped[int]
    team_a_id: Mapped[str | None] = mapped_column(ForeignKey("scrim_teams.id"), nullable=True)
    team_b_id: Mapped[str | None] = mapped_column(ForeignKey("scrim_teams.id"), nullable=True)
    score_a: Mapped[int | None] = mapped_column(nullable=True)
    score_b: Mapped[int | None] = mapped_column(nullable=True)
    winner_id: Mapped[str | None] = mapped_column(ForeignKey("scrim_teams.id"), nullable=True)
    decision_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("scrim_users.id",name="fk_tournament_decided_by"), nullable=True)
    decided_at: Mapped[int | None] = mapped_column(nullable=True)
    scheduled_at: Mapped[int|None] = mapped_column(nullable=True)


class TournamentReport(Base):
    __tablename__ = "scrim_tournament_reports"
    match_id: Mapped[str] = mapped_column(ForeignKey("scrim_tournament_matches.id"), primary_key=True)
    team_id: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id"), primary_key=True)
    wins_a: Mapped[int]
    wins_b: Mapped[int]
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(default=now)


class TournamentMaterial(Base):
    __tablename__="scrim_tournament_materials"
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    match_id: Mapped[str]=mapped_column(ForeignKey("scrim_tournament_matches.id",ondelete="CASCADE"),index=True)
    author_id: Mapped[str]=mapped_column(ForeignKey("scrim_users.id"))
    team_id: Mapped[str|None]=mapped_column(ForeignKey("scrim_teams.id"),nullable=True)
    kind: Mapped[str]=mapped_column(String(16))
    note: Mapped[str]=mapped_column(Text)
    url: Mapped[str]=mapped_column(String(500),default="")
    created_at: Mapped[int]=mapped_column(default=now)


class Application(Base):
    __tablename__ = "scrim_applications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    team_id: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id"), index=True)
    position: Mapped[str] = mapped_column(String(12))
    note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[int] = mapped_column(default=now)
    expires_at: Mapped[int]


class ScrimShift(Base):
    """Pending reschedule; active booking remains on Scrim.until acceptance."""
    __tablename__ = "scrim_pending_shifts"
    scrim_id: Mapped[str] = mapped_column(ForeignKey("scrim_series.id"), primary_key=True)
    team_id: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id"))
    starts_at: Mapped[int]
    duration_minutes: Mapped[int]
    created_at: Mapped[int] = mapped_column(default=now)


class TrainingItem(Base):
    __tablename__ = "scrim_training_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id",ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12), index=True)
    title: Mapped[str] = mapped_column(String(100))
    note: Mapped[str] = mapped_column(Text, default="")
    player_ref: Mapped[str] = mapped_column(String(80), default="")
    match_id: Mapped[str] = mapped_column(String(100), default="")
    minute: Mapped[int | None] = mapped_column(nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[int] = mapped_column(default=now)


class GameLink(Base):
    """Saved reference to a public profile. Not proof of Riot account ownership."""
    __tablename__ = "scrim_game_links"
    __table_args__=(UniqueConstraint("user_id","platform","name_key","tag_key",name="uq_scrim_saved_game_profile"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id",ondelete="CASCADE"),index=True)
    platform: Mapped[str] = mapped_column(String(8))
    game_name: Mapped[str] = mapped_column(String(80))
    tag_line: Mapped[str] = mapped_column(String(24))
    name_key: Mapped[str] = mapped_column(String(80))
    tag_key: Mapped[str] = mapped_column(String(24))
    puuid: Mapped[str | None] = mapped_column(String(128),nullable=True)
    source: Mapped[str] = mapped_column(String(12),default="manual")
    created_at: Mapped[int] = mapped_column(default=now)


class TeamTrainingTask(Base):
    __tablename__ = "scrim_team_training"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    team_id: Mapped[str] = mapped_column(ForeignKey("scrim_teams.id"), index=True)
    author_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id"))
    assignee_id: Mapped[str | None] = mapped_column(ForeignKey("scrim_users.id"),nullable=True)
    title: Mapped[str] = mapped_column(String(100))
    note: Mapped[str] = mapped_column(Text, default="")
    match_ref: Mapped[str] = mapped_column(String(100),default="")
    due_at: Mapped[int | None] = mapped_column(nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean,default=False)
    created_at: Mapped[int] = mapped_column(default=now)


class TeamTrainingReport(Base):
    __tablename__="scrim_team_training_reports"
    task_id: Mapped[str]=mapped_column(ForeignKey("scrim_team_training.id",ondelete="CASCADE"),primary_key=True)
    user_id: Mapped[str]=mapped_column(ForeignKey("scrim_users.id",ondelete="CASCADE"),primary_key=True)
    note: Mapped[str]=mapped_column(Text)
    updated_at: Mapped[int]=mapped_column(default=now,onupdate=now)


class TeamTrainingNote(Base):
    __tablename__="scrim_team_training_notes"
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    team_id: Mapped[str]=mapped_column(ForeignKey("scrim_teams.id"),index=True)
    author_id: Mapped[str]=mapped_column(ForeignKey("scrim_users.id"))
    title: Mapped[str]=mapped_column(String(100))
    note: Mapped[str]=mapped_column(Text)
    match_ref: Mapped[str]=mapped_column(String(100),default="")
    visible_to_team: Mapped[bool]=mapped_column(Boolean,default=False,server_default=false())
    created_at: Mapped[int]=mapped_column(default=now)
    updated_at: Mapped[int]=mapped_column(default=now,onupdate=now)

class ScrimResolution(Base):
    __tablename__ = "scrim_resolutions"
    scrim_id: Mapped[str] = mapped_column(ForeignKey("scrim_series.id"),primary_key=True)
    resolver_id: Mapped[str] = mapped_column(ForeignKey("scrim_users.id"))
    score_a: Mapped[int]
    score_b: Mapped[int]
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(default=now)


class PersonalChallenge(Base):
    __tablename__="scrim_personal_challenges"
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id: Mapped[str]=mapped_column(ForeignKey("scrim_users.id",ondelete="CASCADE"),index=True)
    link_id: Mapped[str|None]=mapped_column(ForeignKey("scrim_game_links.id",ondelete="SET NULL"),nullable=True)
    profile: Mapped[dict]=mapped_column(JSON)
    template_id: Mapped[str]=mapped_column(String(24))
    starts_at: Mapped[int]
    ends_at: Mapped[int]
    demo_mode: Mapped[bool]=mapped_column(Boolean,default=False)
    status: Mapped[str]=mapped_column(String(16),default="active")
    best_value: Mapped[int|None]=mapped_column(nullable=True)
    best_match_id: Mapped[str|None]=mapped_column(String(100),nullable=True)


class FriendlyDuel(Base):
    __tablename__="scrim_friendly_duels"
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    inviter_id: Mapped[str]=mapped_column(ForeignKey("scrim_users.id"),index=True)
    invitee_id: Mapped[str]=mapped_column(ForeignKey("scrim_users.id"),index=True)
    link_a_id: Mapped[str|None]=mapped_column(ForeignKey("scrim_game_links.id",ondelete="SET NULL"),nullable=True)
    link_b_id: Mapped[str|None]=mapped_column(ForeignKey("scrim_game_links.id",ondelete="SET NULL"),nullable=True)
    profile_a: Mapped[dict]=mapped_column(JSON)
    profile_b: Mapped[dict|None]=mapped_column(JSON,nullable=True)
    template_id: Mapped[str]=mapped_column(String(24))
    duration_days: Mapped[int]
    created_at: Mapped[int]=mapped_column(default=now)
    invite_expires_at: Mapped[int]
    starts_at: Mapped[int|None]=mapped_column(nullable=True)
    ends_at: Mapped[int|None]=mapped_column(nullable=True)
    demo_mode: Mapped[bool]=mapped_column(Boolean,default=False)
    status: Mapped[str]=mapped_column(String(16),default="pending")
    a_best: Mapped[int|None]=mapped_column(nullable=True)
    b_best: Mapped[int|None]=mapped_column(nullable=True)
    a_match_id: Mapped[str|None]=mapped_column(String(100),nullable=True)
    b_match_id: Mapped[str|None]=mapped_column(String(100),nullable=True)
    winner_id: Mapped[str|None]=mapped_column(ForeignKey("scrim_users.id"),nullable=True)


class ScrimDisputeMessage(Base):
    __tablename__="scrim_dispute_messages"
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    scrim_id: Mapped[str]=mapped_column(ForeignKey("scrim_series.id",ondelete="CASCADE"),index=True)
    author_id: Mapped[str]=mapped_column(ForeignKey("scrim_users.id"))
    team_id: Mapped[str|None]=mapped_column(ForeignKey("scrim_teams.id"),nullable=True)
    kind: Mapped[str]=mapped_column(String(16))
    note: Mapped[str]=mapped_column(Text)
    url: Mapped[str]=mapped_column(String(500),default="")
    created_at: Mapped[int]=mapped_column(default=now)


class UserPreference(Base):
    __tablename__="scrim_user_preferences"
    user_id: Mapped[str]=mapped_column(ForeignKey("scrim_users.id",ondelete="CASCADE"),primary_key=True)
    team: Mapped[bool]=mapped_column(Boolean,default=True,server_default=true())
    scrim: Mapped[bool]=mapped_column(Boolean,default=True,server_default=true())
    tournament: Mapped[bool]=mapped_column(Boolean,default=True,server_default=true())
    training: Mapped[bool]=mapped_column(Boolean,default=True,server_default=true())


class SupportTicket(Base):
    __tablename__="scrim_support_tickets"
    id: Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id: Mapped[str]=mapped_column(ForeignKey("scrim_users.id",ondelete="CASCADE"),index=True)
    category: Mapped[str]=mapped_column(String(16))
    subject: Mapped[str]=mapped_column(String(100))
    body: Mapped[str]=mapped_column(Text)
    status: Mapped[str]=mapped_column(String(16),default="open")
    response: Mapped[str]=mapped_column(Text,default="")
    created_at: Mapped[int]=mapped_column(default=now)
    resolved_at: Mapped[int|None]=mapped_column(nullable=True)


class RiotSharedGate(Base):
    __tablename__="riot_shared_gate"
    id: Mapped[int]=mapped_column(primary_key=True)
    next_at: Mapped[float]=mapped_column(Float,nullable=False,default=0)
    cooldown_until: Mapped[float]=mapped_column(Float,nullable=False,default=0)


class RiotErasureKey(Base):
    __tablename__ = "riot_erasure_keys"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)


class RiotRegionGate(Base):
    __tablename__="riot_region_gate"
    region: Mapped[str] = mapped_column(String(16),primary_key=True)
    next_at: Mapped[float] = mapped_column(Float,nullable=False,default=0)
    cooldown_until: Mapped[float] = mapped_column(Float,nullable=False,default=0)


class RiotMethodPace(Base):
    """Shared learned endpoint pacing without identities, URLs or API keys."""
    __tablename__="riot_method_pace"
    region: Mapped[str]=mapped_column(String(16),primary_key=True)
    method: Mapped[str]=mapped_column(String(32),primary_key=True)
    spacing: Mapped[float]=mapped_column(Float,nullable=False,server_default="0")
    last_at: Mapped[float]=mapped_column(Float,nullable=False,server_default="0")
    responses: Mapped[int]=mapped_column(Integer,nullable=False,server_default="0")
    limited: Mapped[int]=mapped_column(Integer,nullable=False,server_default="0")
    last_limit_type: Mapped[str|None]=mapped_column(String(16),nullable=True)
    retry_after: Mapped[int|None]=mapped_column(Integer,nullable=True)
    advertised_spacing: Mapped[float]=mapped_column(Float,nullable=False,server_default="0")
    clean_successes: Mapped[int]=mapped_column(Integer,nullable=False,server_default="0")
    last_pressure_at: Mapped[float]=mapped_column(Float,nullable=False,server_default="0")
    last_recovery_at: Mapped[float]=mapped_column(Float,nullable=False,server_default="0")
