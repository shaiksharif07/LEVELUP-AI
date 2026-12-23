"""advanced quest engine: objectives, chains, claims, receipts, EXPIRED (Sprint 7 Module 6)

Revision ID: 0011_advanced_quest_engine
Revises: 0010_notifications_and_activity
Create Date: 2026-12-23 15:45:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0011_advanced_quest_engine"
down_revision: Union[str, None] = "0010_notifications_and_activity"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute(
                sa.text("ALTER TYPE queststatus ADD VALUE IF NOT EXISTS 'EXPIRED'")
            )

    # 1. Extend quests (prerequisites, chains, repeatability, duration, min_level)
    with op.batch_alter_table("quests") as batch_op:
        batch_op.add_column(sa.Column("prerequisite_quest_id", sa.UUID(), nullable=True))
        batch_op.add_column(sa.Column("chain_id", sa.String(length=80), nullable=True))
        batch_op.add_column(
            sa.Column(
                "chain_order", sa.Integer(), nullable=False, server_default="0"
            )
        )
        batch_op.add_column(
            sa.Column(
                "is_repeatable",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(
            sa.Column("repeat_cooldown_hours", sa.Integer(), nullable=True)
        )
        batch_op.add_column(sa.Column("duration_hours", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("min_level", sa.Integer(), nullable=False, server_default="1")
        )
        batch_op.create_foreign_key(
            "fk_quests_prerequisite_quest_id_quests",
            "quests",
            ["prerequisite_quest_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(
            "ix_quests_prerequisite_quest_id", ["prerequisite_quest_id"], unique=False
        )
        batch_op.create_index("ix_quests_chain_id", ["chain_id"], unique=False)

    # 2. Extend quest_conditions with optional typed objective_type
    with op.batch_alter_table("quest_conditions") as batch_op:
        batch_op.add_column(
            sa.Column("objective_type", sa.String(length=50), nullable=True)
        )
        batch_op.create_index(
            "ix_quest_conditions_objective_type", ["objective_type"], unique=False
        )

    # 3. Extend hunter_quests with claimed_at and repeat_count
    with op.batch_alter_table("hunter_quests") as batch_op:
        batch_op.add_column(
            sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "repeat_count", sa.Integer(), nullable=False, server_default="0"
            )
        )

    # 4. hunter_quest_objectives
    op.create_table(
        "hunter_quest_objectives",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("hunter_quest_id", sa.UUID(), nullable=False),
        sa.Column("condition_id", sa.UUID(), nullable=True),
        sa.Column("objective_type", sa.String(length=50), nullable=False),
        sa.Column("target_key", sa.String(length=100), nullable=True),
        sa.Column("description", sa.String(length=200), nullable=True),
        sa.Column("current_value", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("target_value", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "is_completed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("current_value >= 0", name="ck_hq_obj_current_nonneg"),
        sa.CheckConstraint("target_value > 0", name="ck_hq_obj_target_pos"),
        sa.ForeignKeyConstraint(
            ["condition_id"], ["quest_conditions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["hunter_quest_id"], ["hunter_quests.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "hunter_quest_id", "condition_id", name="uq_hq_objective_condition"
        ),
    )
    op.create_index(
        "ix_hunter_quest_objectives_hunter_quest_id",
        "hunter_quest_objectives",
        ["hunter_quest_id"],
    )
    op.create_index(
        "ix_hunter_quest_objectives_objective_type",
        "hunter_quest_objectives",
        ["objective_type"],
    )
    op.create_index(
        "ix_hq_obj_hq_completed",
        "hunter_quest_objectives",
        ["hunter_quest_id", "is_completed"],
    )
    op.create_index(
        "ix_hq_obj_type_completed",
        "hunter_quest_objectives",
        ["objective_type", "is_completed"],
    )

    # 5. quest_event_receipts
    op.create_table(
        "quest_event_receipts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("hunter_id", sa.UUID(), nullable=False),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("source_event_id", sa.String(length=128), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["hunter_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "hunter_id", "event_type", "source_event_id", name="uq_quest_event_receipt"
        ),
    )
    op.create_index(
        "ix_quest_event_receipts_hunter_id", "quest_event_receipts", ["hunter_id"]
    )

    # 6. quest_claims
    op.create_table(
        "quest_claims",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("hunter_quest_id", sa.UUID(), nullable=False),
        sa.Column("hunter_id", sa.UUID(), nullable=False),
        sa.Column("quest_id", sa.UUID(), nullable=False),
        sa.Column("xp_earned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("gold_earned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reward_snapshot", sa.JSON(), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["hunter_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["hunter_quest_id"], ["hunter_quests.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["quest_id"], ["quests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("hunter_quest_id", name="uq_quest_claim_hq"),
    )
    op.create_index("ix_quest_claims_hunter_id", "quest_claims", ["hunter_id"])
    op.create_index("ix_quest_claims_quest_id", "quest_claims", ["quest_id"])
    op.create_index(
        "ix_quest_claims_hunter_quest", "quest_claims", ["hunter_id", "quest_id"]
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table in ("quest_claims", "quest_event_receipts", "hunter_quest_objectives"):
        count = int(bind.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar() or 0)
        if count > 0:
            raise RuntimeError(
                f"Cannot safely downgrade 0011_advanced_quest_engine: table '{table}' "
                f"contains {count} row(s). Export or archive quest engine data before downgrading."
            )

    op.drop_table("quest_claims")
    op.drop_table("quest_event_receipts")
    op.drop_table("hunter_quest_objectives")

    with op.batch_alter_table("hunter_quests") as batch_op:
        batch_op.drop_column("repeat_count")
        batch_op.drop_column("claimed_at")

    with op.batch_alter_table("quest_conditions") as batch_op:
        batch_op.drop_index("ix_quest_conditions_objective_type")
        batch_op.drop_column("objective_type")

    with op.batch_alter_table("quests") as batch_op:
        batch_op.drop_index("ix_quests_chain_id")
        batch_op.drop_index("ix_quests_prerequisite_quest_id")
        batch_op.drop_constraint("fk_quests_prerequisite_quest_id_quests", type_="foreignkey")
        batch_op.drop_column("min_level")
        batch_op.drop_column("duration_hours")
        batch_op.drop_column("repeat_cooldown_hours")
        batch_op.drop_column("is_repeatable")
        batch_op.drop_column("chain_order")
        batch_op.drop_column("chain_id")
        batch_op.drop_column("prerequisite_quest_id")
