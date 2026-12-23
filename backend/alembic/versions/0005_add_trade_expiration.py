"""add expires_at and EXPIRED status to trades (Sprint 7 Module 2)

Revision ID: 0005_add_trade_expiration
Revises: 0004_add_player_trades
Create Date: 2026-12-23 09:40:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_add_trade_expiration"
down_revision: Union[str, None] = "0004_add_player_trades"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        # PostgreSQL requires ALTER TYPE ... ADD VALUE outside a transaction block
        with op.get_context().autocommit_block():
            op.execute(
                sa.text("ALTER TYPE tradestatus ADD VALUE IF NOT EXISTS 'EXPIRED'")
            )

    op.add_column(
        "trades",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_trades_expires_at", "trades", ["expires_at"], unique=False)
    op.create_index(
        "ix_trades_status_expires_at",
        "trades",
        ["status", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_trades_status_expires_at", table_name="trades")
    op.drop_index("ix_trades_expires_at", table_name="trades")
    op.drop_column("trades", "expires_at")
    # Note: PostgreSQL does not support removing a single ENUM value in-place;
    # revision 0004's downgrade drops the entire tradestatus type.
