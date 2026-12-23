"""add combat, enemy definitions, encounters, logs, and reward claims (Sprint 8 Module 1)

Revision ID: 0012_combat_and_encounters
Revises: 0011_advanced_quest_engine
Create Date: 2026-12-23 15:58:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0012_combat_and_encounters"
down_revision: Union[str, None] = "0011_advanced_quest_engine"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ENEMY_TYPE_VALUES = ("MINION", "ELITE", "MINI_BOSS", "BOSS", "WORLD_BOSS")
_ENCOUNTER_STATUS_VALUES = ("ACTIVE", "VICTORY", "DEFEAT", "CANCELLED", "EXPIRED")


def _enum_type(name: str, values: tuple[str, ...]) -> sa.Enum:
    if op.get_bind().dialect.name == "postgresql":
        return postgresql.ENUM(*values, name=name, create_type=False)  # type: ignore[return-value]
    return sa.Enum(*values, name=name)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        postgresql.ENUM(*_ENEMY_TYPE_VALUES, name="enemytype").create(
            bind, checkfirst=True
        )
        postgresql.ENUM(*_ENCOUNTER_STATUS_VALUES, name="encounterstatus").create(
            bind, checkfirst=True
        )

    op.create_table(
        "enemy_definitions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column(
            "enemy_type",
            _enum_type("enemytype", _ENEMY_TYPE_VALUES),
            nullable=False,
        ),
        sa.Column("level", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("difficulty_rating", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("max_hp", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("attack_power", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("magic_power", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("defense", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("magic_defense", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("accuracy", sa.Float(), nullable=False, server_default="0.85"),
        sa.Column("evasion", sa.Float(), nullable=False, server_default="0.05"),
        sa.Column("critical_chance", sa.Float(), nullable=False, server_default="0.05"),
        sa.Column("critical_damage", sa.Float(), nullable=False, server_default="1.5"),
        sa.Column("xp_reward", sa.Integer(), nullable=False, server_default="25"),
        sa.Column("gold_reward", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("drop_table", sa.JSON(), nullable=True),
        sa.Column("is_boss", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("level >= 1", name="ck_enemy_level_pos"),
        sa.CheckConstraint("max_hp > 0", name="ck_enemy_max_hp_pos"),
        sa.CheckConstraint("attack_power >= 0", name="ck_enemy_atk_nonneg"),
        sa.CheckConstraint("defense >= 0", name="ck_enemy_def_nonneg"),
        sa.CheckConstraint("xp_reward >= 0", name="ck_enemy_xp_nonneg"),
        sa.CheckConstraint("gold_reward >= 0", name="ck_enemy_gold_nonneg"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_enemy_definitions_code", "enemy_definitions", ["code"], unique=True)
    op.create_index("ix_enemy_definitions_name", "enemy_definitions", ["name"])
    op.create_index("ix_enemy_definitions_enemy_type", "enemy_definitions", ["enemy_type"])
    op.create_index("ix_enemy_definitions_is_boss", "enemy_definitions", ["is_boss"])
    op.create_index("ix_enemy_definitions_is_active", "enemy_definitions", ["is_active"])

    op.create_table(
        "combat_encounters",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("hunter_id", sa.UUID(), nullable=False),
        sa.Column("enemy_id", sa.UUID(), nullable=False),
        sa.Column("dungeon_raid_id", sa.UUID(), nullable=True),
        sa.Column(
            "status",
            _enum_type("encounterstatus", _ENCOUNTER_STATUS_VALUES),
            nullable=False,
        ),
        sa.Column("turn_number", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("player_hp", sa.Integer(), nullable=False),
        sa.Column("player_max_hp", sa.Integer(), nullable=False),
        sa.Column("player_mp", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("player_max_mp", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("enemy_hp", sa.Integer(), nullable=False),
        sa.Column("enemy_max_hp", sa.Integer(), nullable=False),
        sa.Column(
            "player_defending", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("skill_cooldowns", sa.JSON(), nullable=False),
        sa.Column("rng_seed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "reward_claimed", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("rewards_snapshot", sa.JSON(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("player_hp >= 0", name="ck_enc_player_hp_nonneg"),
        sa.CheckConstraint("player_max_hp > 0", name="ck_enc_player_max_hp_pos"),
        sa.CheckConstraint("enemy_hp >= 0", name="ck_enc_enemy_hp_nonneg"),
        sa.CheckConstraint("enemy_max_hp > 0", name="ck_enc_enemy_max_hp_pos"),
        sa.CheckConstraint("turn_number >= 0", name="ck_enc_turn_nonneg"),
        sa.ForeignKeyConstraint(["dungeon_raid_id"], ["dungeon_raids.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["enemy_id"], ["enemy_definitions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["hunter_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_combat_encounters_hunter_id", "combat_encounters", ["hunter_id"])
    op.create_index("ix_combat_encounters_enemy_id", "combat_encounters", ["enemy_id"])
    op.create_index(
        "ix_combat_encounters_dungeon_raid_id", "combat_encounters", ["dungeon_raid_id"]
    )
    op.create_index("ix_combat_encounters_status", "combat_encounters", ["status"])
    op.create_index("ix_combat_encounters_expires_at", "combat_encounters", ["expires_at"])
    op.create_index(
        "ix_combat_enc_hunter_status", "combat_encounters", ["hunter_id", "status"]
    )
    op.create_index(
        "ix_combat_enc_status_expires", "combat_encounters", ["status", "expires_at"]
    )

    op.create_table(
        "combat_action_logs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("encounter_id", sa.UUID(), nullable=False),
        sa.Column("turn_number", sa.Integer(), nullable=False),
        sa.Column("actor", sa.String(length=20), nullable=False),
        sa.Column("action_type", sa.String(length=40), nullable=False),
        sa.Column("skill_id", sa.UUID(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("is_hit", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_evaded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_critical", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("damage_dealt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("mp_spent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("target_hp_after", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["encounter_id"], ["combat_encounters.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "encounter_id", "idempotency_key", name="uq_combat_action_idem"
        ),
    )
    op.create_index(
        "ix_combat_action_logs_encounter_id", "combat_action_logs", ["encounter_id"]
    )
    op.create_index(
        "ix_combat_logs_enc_turn", "combat_action_logs", ["encounter_id", "turn_number"]
    )

    op.create_table(
        "combat_reward_claims",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("encounter_id", sa.UUID(), nullable=False),
        sa.Column("hunter_id", sa.UUID(), nullable=False),
        sa.Column("enemy_id", sa.UUID(), nullable=False),
        sa.Column("xp_earned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("gold_earned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rewards_snapshot", sa.JSON(), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["encounter_id"], ["combat_encounters.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["enemy_id"], ["enemy_definitions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["hunter_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("encounter_id", name="uq_combat_reward_encounter"),
    )
    op.create_index(
        "ix_combat_reward_hunter", "combat_reward_claims", ["hunter_id"]
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table in (
        "combat_reward_claims",
        "combat_action_logs",
        "combat_encounters",
        "enemy_definitions",
    ):
        count = int(bind.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar() or 0)
        if count > 0:
            raise RuntimeError(
                f"Cannot safely downgrade 0012_combat_and_encounters: table '{table}' "
                f"contains {count} row(s). Export or archive combat data before downgrading."
            )

    op.drop_table("combat_reward_claims")
    op.drop_table("combat_action_logs")
    op.drop_table("combat_encounters")
    op.drop_table("enemy_definitions")

    if bind.dialect.name == "postgresql":
        for enum_name in ("encounterstatus", "enemytype"):
            postgresql.ENUM(name=enum_name).drop(bind, checkfirst=True)
