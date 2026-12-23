"""add social system: profile privacy, friendships, blocks, guilds (Sprint 7 Module 4)

Revision ID: 0009_add_social_and_guilds
Revises: 0008_historical_retention_fks
Create Date: 2026-12-23 11:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0009_add_social_and_guilds"
down_revision: Union[str, None] = "0008_historical_retention_fks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FRIEND_REQ_ENUM_VALUES = ("PENDING", "ACCEPTED", "REJECTED", "CANCELLED")
_GUILD_ROLE_ENUM_VALUES = ("LEADER", "OFFICER", "MEMBER")
_GUILD_VIS_ENUM_VALUES = ("PUBLIC", "INVITE_ONLY", "PRIVATE")
_GUILD_INV_ENUM_VALUES = ("PENDING", "ACCEPTED", "REJECTED", "CANCELLED", "EXPIRED")


def _enum_type(name: str, values: tuple[str, ...]) -> sa.Enum:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        return postgresql.ENUM(*values, name=name, create_type=False)  # type: ignore[return-value]
    return sa.Enum(*values, name=name)


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "postgresql":
        postgresql.ENUM(*_FRIEND_REQ_ENUM_VALUES, name="friendrequeststatus").create(
            bind, checkfirst=True
        )
        postgresql.ENUM(*_GUILD_ROLE_ENUM_VALUES, name="guildrole").create(
            bind, checkfirst=True
        )
        postgresql.ENUM(*_GUILD_VIS_ENUM_VALUES, name="guildvisibility").create(
            bind, checkfirst=True
        )
        postgresql.ENUM(*_GUILD_INV_ENUM_VALUES, name="guildinvitationstatus").create(
            bind, checkfirst=True
        )

    # 1. Extend profiles with privacy visibility & bio
    with op.batch_alter_table("profiles") as batch_op:
        batch_op.add_column(
            sa.Column(
                "profile_visibility",
                sa.String(length=20),
                nullable=False,
                server_default="PUBLIC",
            )
        )
        batch_op.add_column(sa.Column("bio", sa.String(length=280), nullable=True))
        batch_op.create_check_constraint(
            "ck_profile_visibility_valid",
            "profile_visibility IN ('PUBLIC', 'FRIENDS_ONLY', 'PRIVATE')",
        )
        batch_op.create_index(
            "ix_profiles_profile_visibility", ["profile_visibility"], unique=False
        )

    # 2. friend_requests
    op.create_table(
        "friend_requests",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("sender_id", sa.UUID(), nullable=False),
        sa.Column("recipient_id", sa.UUID(), nullable=False),
        sa.Column(
            "status",
            _enum_type("friendrequeststatus", _FRIEND_REQ_ENUM_VALUES),
            nullable=False,
        ),
        sa.Column("message", sa.String(length=255), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("sender_id <> recipient_id", name="ck_friend_req_no_self"),
        sa.ForeignKeyConstraint(["recipient_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sender_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "sender_id", "idempotency_key", name="uq_friend_req_sender_idem"
        ),
    )
    op.create_index("ix_friend_requests_sender_id", "friend_requests", ["sender_id"])
    op.create_index("ix_friend_requests_recipient_id", "friend_requests", ["recipient_id"])
    op.create_index("ix_friend_requests_status", "friend_requests", ["status"])
    op.create_index(
        "ix_friend_req_recipient_status", "friend_requests", ["recipient_id", "status"]
    )
    op.create_index(
        "ix_friend_req_sender_status", "friend_requests", ["sender_id", "status"]
    )
    op.create_index(
        "ix_friend_req_pending_pair",
        "friend_requests",
        ["sender_id", "recipient_id"],
        unique=True,
        sqlite_where=sa.text("status = 'PENDING'"),
        postgresql_where=sa.text("status = 'PENDING'"),
    )

    # 3. friendships
    op.create_table(
        "friendships",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_low_id", sa.UUID(), nullable=False),
        sa.Column("user_high_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "user_low_id < user_high_id", name="ck_friendship_canonical_order"
        ),
        sa.ForeignKeyConstraint(["user_high_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_low_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_low_id", "user_high_id", name="uq_friendship_pair"),
    )
    op.create_index("ix_friendships_user_low_id", "friendships", ["user_low_id"])
    op.create_index("ix_friendships_user_high_id", "friendships", ["user_high_id"])
    op.create_index(
        "ix_friendships_low_created", "friendships", ["user_low_id", "created_at"]
    )
    op.create_index(
        "ix_friendships_high_created", "friendships", ["user_high_id", "created_at"]
    )

    # 4. player_blocks
    op.create_table(
        "player_blocks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("blocker_id", sa.UUID(), nullable=False),
        sa.Column("blocked_id", sa.UUID(), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("blocker_id <> blocked_id", name="ck_player_block_no_self"),
        sa.ForeignKeyConstraint(["blocked_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["blocker_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("blocker_id", "blocked_id", name="uq_player_block_pair"),
    )
    op.create_index("ix_player_blocks_blocker_id", "player_blocks", ["blocker_id"])
    op.create_index("ix_player_blocks_blocked_id", "player_blocks", ["blocked_id"])

    # 5. guilds
    op.create_table(
        "guilds",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("tag", sa.String(length=10), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column(
            "visibility",
            _enum_type("guildvisibility", _GUILD_VIS_ENUM_VALUES),
            nullable=False,
        ),
        sa.Column("leader_id", sa.UUID(), nullable=True),
        sa.Column("max_members", sa.Integer(), nullable=False),
        sa.Column("is_disbanded", sa.Boolean(), nullable=False),
        sa.Column("disbanded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "max_members >= 2 AND max_members <= 200", name="ck_guild_max_members_range"
        ),
        sa.ForeignKeyConstraint(["leader_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_guilds_name", "guilds", ["name"], unique=True)
    op.create_index("ix_guilds_tag", "guilds", ["tag"], unique=True)
    op.create_index("ix_guilds_visibility", "guilds", ["visibility"])
    op.create_index("ix_guilds_leader_id", "guilds", ["leader_id"])
    op.create_index("ix_guilds_is_disbanded", "guilds", ["is_disbanded"])
    op.create_index(
        "ix_guilds_visibility_disbanded", "guilds", ["visibility", "is_disbanded"]
    )

    # 6. guild_memberships
    op.create_table(
        "guild_memberships",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("guild_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "role",
            _enum_type("guildrole", _GUILD_ROLE_ENUM_VALUES),
            nullable=False,
        ),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["guild_id"], ["guilds.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("guild_id", "user_id", name="uq_guild_membership_pair"),
    )
    op.create_index("ix_guild_memberships_guild_id", "guild_memberships", ["guild_id"])
    op.create_index("ix_guild_memberships_user_id", "guild_memberships", ["user_id"])
    op.create_index("ix_guild_memberships_role", "guild_memberships", ["role"])
    op.create_index(
        "ix_guild_memberships_guild_role", "guild_memberships", ["guild_id", "role"]
    )
    op.create_index(
        "uq_guild_single_leader",
        "guild_memberships",
        ["guild_id"],
        unique=True,
        sqlite_where=sa.text("role = 'LEADER'"),
        postgresql_where=sa.text("role = 'LEADER'"),
    )

    # 7. guild_invitations
    op.create_table(
        "guild_invitations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("guild_id", sa.UUID(), nullable=False),
        sa.Column("inviter_id", sa.UUID(), nullable=True),
        sa.Column("invitee_id", sa.UUID(), nullable=False),
        sa.Column(
            "status",
            _enum_type("guildinvitationstatus", _GUILD_INV_ENUM_VALUES),
            nullable=False,
        ),
        sa.Column("message", sa.String(length=255), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["guild_id"], ["guilds.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invitee_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["inviter_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "inviter_id", "idempotency_key", name="uq_guild_invite_inviter_idem"
        ),
    )
    op.create_index("ix_guild_invitations_guild_id", "guild_invitations", ["guild_id"])
    op.create_index("ix_guild_invitations_inviter_id", "guild_invitations", ["inviter_id"])
    op.create_index("ix_guild_invitations_invitee_id", "guild_invitations", ["invitee_id"])
    op.create_index("ix_guild_invitations_status", "guild_invitations", ["status"])
    op.create_index("ix_guild_invitations_expires_at", "guild_invitations", ["expires_at"])
    op.create_index(
        "ix_guild_invites_invitee_status", "guild_invitations", ["invitee_id", "status"]
    )
    op.create_index(
        "ix_guild_invites_status_expires_at", "guild_invitations", ["status", "expires_at"]
    )
    op.create_index(
        "ix_guild_invite_pending_pair",
        "guild_invitations",
        ["guild_id", "invitee_id"],
        unique=True,
        sqlite_where=sa.text("status = 'PENDING'"),
        postgresql_where=sa.text("status = 'PENDING'"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    # Guard against accidental data loss on populated databases
    for table in (
        "guild_invitations",
        "guild_memberships",
        "guilds",
        "player_blocks",
        "friendships",
        "friend_requests",
    ):
        count = int(bind.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar() or 0)
        if count > 0:
            raise RuntimeError(
                f"Cannot safely downgrade 0009_add_social_and_guilds: table '{table}' "
                f"contains {count} row(s). Export or archive social/guild data before downgrading."
            )

    op.drop_table("guild_invitations")
    op.drop_table("guild_memberships")
    op.drop_table("guilds")
    op.drop_table("player_blocks")
    op.drop_table("friendships")
    op.drop_table("friend_requests")

    with op.batch_alter_table("profiles") as batch_op:
        batch_op.drop_index("ix_profiles_profile_visibility")
        batch_op.drop_constraint("ck_profile_visibility_valid", type_="check")
        batch_op.drop_column("bio")
        batch_op.drop_column("profile_visibility")

    if bind.dialect.name == "postgresql":
        for enum_name in (
            "guildinvitationstatus",
            "guildvisibility",
            "guildrole",
            "friendrequeststatus",
        ):
            postgresql.ENUM(name=enum_name).drop(bind, checkfirst=True)
