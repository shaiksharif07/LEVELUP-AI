"""extend notifications and add activity_events table (Sprint 7 Module 5)

Revision ID: 0010_add_notifications_and_activity
Revises: 0009_add_social_and_guilds
Create Date: 2026-12-23 15:25:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0010_add_notifications_and_activity"
down_revision: Union[str, None] = "0009_add_social_and_guilds"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Additive notification extensions (preserves all existing rows)
    with op.batch_alter_table("notifications") as batch_op:
        batch_op.add_column(
            sa.Column(
                "category",
                sa.String(length=32),
                nullable=False,
                server_default="SYSTEM",
            )
        )
        batch_op.add_column(sa.Column("event_type", sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column("actor_id", sa.UUID(), nullable=True))
        batch_op.add_column(sa.Column("payload", sa.JSON(), nullable=True))
        batch_op.add_column(
            sa.Column("source_event_id", sa.String(length=128), nullable=True)
        )
        batch_op.add_column(
            sa.Column("read_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "is_archived",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.create_check_constraint(
            "ck_notification_category_valid",
            "category IN ('SYSTEM', 'SOCIAL', 'GUILD', 'PROGRESSION', 'DUNGEON')",
        )
        batch_op.create_foreign_key(
            "fk_notifications_actor_id_users",
            "users",
            ["actor_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_unique_constraint(
            "uq_notification_user_source_event",
            ["user_id", "source_event_id"],
        )
        batch_op.create_index("ix_notifications_user_id", ["user_id"], unique=False)
        batch_op.create_index("ix_notifications_category", ["category"], unique=False)
        batch_op.create_index("ix_notifications_event_type", ["event_type"], unique=False)
        batch_op.create_index("ix_notifications_actor_id", ["actor_id"], unique=False)
        batch_op.create_index("ix_notifications_is_archived", ["is_archived"], unique=False)
        batch_op.create_index(
            "ix_notifications_user_read_archived_created",
            ["user_id", "is_read", "is_archived", "created_at"],
            unique=False,
        )

    # 2. activity_events
    op.create_table(
        "activity_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        sa.Column("guild_id", sa.UUID(), nullable=True),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column(
            "visibility",
            sa.String(length=20),
            nullable=False,
            server_default="PUBLIC",
        ),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("source_event_id", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "category IN ('SOCIAL', 'GUILD', 'PROGRESSION')",
            name="ck_activity_category_valid",
        ),
        sa.CheckConstraint(
            "visibility IN ('PUBLIC', 'FRIENDS_ONLY', 'PRIVATE')",
            name="ck_activity_visibility_valid",
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["guild_id"], ["guilds.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "event_type", "source_event_id", name="uq_activity_event_source"
        ),
    )
    op.create_index("ix_activity_events_actor_id", "activity_events", ["actor_id"])
    op.create_index("ix_activity_events_guild_id", "activity_events", ["guild_id"])
    op.create_index("ix_activity_events_category", "activity_events", ["category"])
    op.create_index("ix_activity_events_event_type", "activity_events", ["event_type"])
    op.create_index("ix_activity_events_visibility", "activity_events", ["visibility"])
    op.create_index("ix_activity_events_created_at", "activity_events", ["created_at"])
    op.create_index(
        "ix_activity_events_actor_created", "activity_events", ["actor_id", "created_at"]
    )
    op.create_index(
        "ix_activity_events_guild_created", "activity_events", ["guild_id", "created_at"]
    )
    op.create_index(
        "ix_activity_events_vis_created", "activity_events", ["visibility", "created_at"]
    )


def downgrade() -> None:
    bind = op.get_bind()
    act_count = int(
        bind.execute(sa.text("SELECT COUNT(*) FROM activity_events")).scalar() or 0
    )
    if act_count > 0:
        raise RuntimeError(
            f"Cannot safely downgrade 0010_add_notifications_and_activity: "
            f"activity_events contains {act_count} row(s). Export or archive before downgrading."
        )
    notif_ext_count = int(
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM notifications "
                "WHERE source_event_id IS NOT NULL OR is_archived = TRUE"
            )
            if bind.dialect.name == "postgresql"
            else sa.text(
                "SELECT COUNT(*) FROM notifications "
                "WHERE source_event_id IS NOT NULL OR is_archived = 1"
            )
        ).scalar()
        or 0
    )
    if notif_ext_count > 0:
        raise RuntimeError(
            f"Cannot safely downgrade 0010_add_notifications_and_activity: "
            f"{notif_ext_count} notification(s) contain idempotency or archival state. "
            "Export or archive before downgrading."
        )

    op.drop_table("activity_events")

    with op.batch_alter_table("notifications") as batch_op:
        batch_op.drop_index("ix_notifications_user_read_archived_created")
        batch_op.drop_index("ix_notifications_is_archived")
        batch_op.drop_index("ix_notifications_actor_id")
        batch_op.drop_index("ix_notifications_event_type")
        batch_op.drop_index("ix_notifications_category")
        batch_op.drop_index("ix_notifications_user_id")
        batch_op.drop_constraint("uq_notification_user_source_event", type_="unique")
        batch_op.drop_constraint("fk_notifications_actor_id_users", type_="foreignkey")
        batch_op.drop_constraint("ck_notification_category_valid", type_="check")
        batch_op.drop_column("archived_at")
        batch_op.drop_column("is_archived")
        batch_op.drop_column("read_at")
        batch_op.drop_column("source_event_id")
        batch_op.drop_column("payload")
        batch_op.drop_column("actor_id")
        batch_op.drop_column("event_type")
        batch_op.drop_column("category")
