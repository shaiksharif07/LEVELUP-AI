"""add trades table for atomic player-to-player trading (Sprint 7 Module 1)

Revision ID: 0004_add_player_trades
Revises: 0003_add_outbox_lease_fields
Create Date: 2026-12-23 09:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_add_player_trades"
down_revision: Union[str, None] = "0003_add_outbox_lease_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "trades",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("initiator_id", sa.UUID(), nullable=False),
        sa.Column("counterparty_id", sa.UUID(), nullable=False),
        sa.Column("initiator_gold", sa.Integer(), nullable=False),
        sa.Column("counterparty_gold", sa.Integer(), nullable=False),
        sa.Column("initiator_item_ids", sa.JSON(), nullable=False),
        sa.Column("counterparty_item_ids", sa.JSON(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("PENDING", "ACCEPTED", "REJECTED", "CANCELLED", name="tradestatus"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("message", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "initiator_id <> counterparty_id",
            name="ck_trade_no_self_trade",
        ),
        sa.CheckConstraint("initiator_gold >= 0", name="ck_trade_initiator_gold_nonneg"),
        sa.CheckConstraint(
            "counterparty_gold >= 0",
            name="ck_trade_counterparty_gold_nonneg",
        ),
        sa.ForeignKeyConstraint(["counterparty_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["initiator_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "initiator_id",
            "idempotency_key",
            name="uq_trade_initiator_idempotency",
        ),
    )
    op.create_index(
        "ix_trades_counterparty_id",
        "trades",
        ["counterparty_id"],
        unique=False,
    )
    op.create_index(
        "ix_trades_counterparty_status",
        "trades",
        ["counterparty_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_trades_initiator_id",
        "trades",
        ["initiator_id"],
        unique=False,
    )
    op.create_index(
        "ix_trades_initiator_status",
        "trades",
        ["initiator_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_trades_status",
        "trades",
        ["status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_trades_status", table_name="trades")
    op.drop_index("ix_trades_initiator_status", table_name="trades")
    op.drop_index("ix_trades_initiator_id", table_name="trades")
    op.drop_index("ix_trades_counterparty_status", table_name="trades")
    op.drop_index("ix_trades_counterparty_id", table_name="trades")
    op.drop_table("trades")

    if op.get_bind().dialect.name == "postgresql":
        op.execute(sa.text("DROP TYPE IF EXISTS tradestatus"))
