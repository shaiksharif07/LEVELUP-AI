"""add combat_status_effects table and enemy effect definitions (Sprint 8 Module 3)

Revision ID: 0014_combat_status_effects
Revises: 0013_combat_player_snapshot
Create Date: 2026-12-24 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0014_combat_status_effects"
down_revision: Union[str, None] = "0013_combat_player_snapshot"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("enemy_definitions") as batch_op:
        batch_op.add_column(sa.Column("status_effects", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("status_resistances", sa.JSON(), nullable=True))

    op.create_table(
        "combat_status_effects",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("encounter_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("effect_type", sa.String(length=40), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("source_id", sa.String(length=80), nullable=True),
        sa.Column("target", sa.String(length=20), nullable=False),
        sa.Column("magnitude", sa.Float(), nullable=False, server_default="0"),
        sa.Column("is_percentage", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("remaining_turns", sa.Integer(), nullable=False),
        sa.Column("max_duration", sa.Integer(), nullable=False),
        sa.Column("stacks", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("max_stacks", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("stack_policy", sa.String(length=20), nullable=False, server_default="REFRESH"),
        sa.Column("shield_remaining", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("applied_turn", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_tick_turn", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("remaining_turns >= 0", name="ck_cse_turns_nonneg"),
        sa.CheckConstraint("max_duration >= 1", name="ck_cse_max_dur_pos"),
        sa.CheckConstraint("stacks >= 1", name="ck_cse_stacks_pos"),
        sa.CheckConstraint("stacks <= max_stacks", name="ck_cse_stacks_bounded"),
        sa.CheckConstraint("magnitude >= 0", name="ck_cse_mag_nonneg"),
        sa.CheckConstraint("shield_remaining >= 0", name="ck_cse_shield_nonneg"),
        sa.ForeignKeyConstraint(
            ["encounter_id"], ["combat_encounters.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_combat_status_effects_encounter_id",
        "combat_status_effects",
        ["encounter_id"],
        unique=False,
    )
    op.create_index(
        "ix_combat_fx_enc_target",
        "combat_status_effects",
        ["encounter_id", "target"],
        unique=False,
    )
    op.create_index(
        "ix_combat_fx_enc_type_target",
        "combat_status_effects",
        ["encounter_id", "effect_type", "target"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    fx_count = int(
        bind.execute(sa.text("SELECT COUNT(*) FROM combat_status_effects")).scalar() or 0
    )
    if fx_count > 0:
        raise RuntimeError(
            f"Cannot safely downgrade 0014_combat_status_effects: {fx_count} "
            "active combat status effect row(s) exist. Clear or archive before downgrading."
        )
    enemy_fx_count = int(
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM enemy_definitions "
                "WHERE status_effects IS NOT NULL OR status_resistances IS NOT NULL"
            )
        ).scalar()
        or 0
    )
    if enemy_fx_count > 0:
        raise RuntimeError(
            f"Cannot safely downgrade 0014_combat_status_effects: {enemy_fx_count} "
            "enemy definition(s) contain status_effects or status_resistances data."
        )

    op.drop_index("ix_combat_fx_enc_type_target", table_name="combat_status_effects")
    op.drop_index("ix_combat_fx_enc_target", table_name="combat_status_effects")
    op.drop_index(
        "ix_combat_status_effects_encounter_id", table_name="combat_status_effects"
    )
    op.drop_table("combat_status_effects")
    with op.batch_alter_table("enemy_definitions") as batch_op:
        batch_op.drop_column("status_resistances")
        batch_op.drop_column("status_effects")