"""add gold_ledger table for immutable economy auditing (Sprint 7 Module 3)

Revision ID: 0006_add_gold_ledger
Revises: 0005_add_trade_expiration
Create Date: 2026-12-23 09:55:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0006_add_gold_ledger"
down_revision: Union[str, None] = "0005_add_trade_expiration"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gold_ledger",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "transaction_type",
            sa.Enum(
                "CREDIT",
                "DEBIT",
                "TRANSFER_IN",
                "TRANSFER_OUT",
                "ADJUSTMENT",
                name="goldtransactiontype",
            ),
            nullable=False,
        ),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("balance_before", sa.Integer(), nullable=False),
        sa.Column("balance_after", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=100), nullable=False),
        sa.Column("reference_type", sa.String(length=50), nullable=True),
        sa.Column("reference_id", sa.String(length=128), nullable=True),
        sa.Column("counterparty_user_id", sa.UUID(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_gold_ledger_amount_pos"),
        sa.CheckConstraint(
            "balance_before >= 0", name="ck_gold_ledger_bal_before_nonneg"
        ),
        sa.CheckConstraint(
            "balance_after >= 0", name="ck_gold_ledger_bal_after_nonneg"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "idempotency_key",
            name="uq_gold_ledger_user_idempotency",
        ),
    )
    op.create_index(
        "ix_gold_ledger_reference",
        "gold_ledger",
        ["reference_type", "reference_id"],
        unique=False,
    )
    op.create_index(
        "ix_gold_ledger_transaction_type",
        "gold_ledger",
        ["transaction_type"],
        unique=False,
    )
    op.create_index(
        "ix_gold_ledger_user_created_at",
        "gold_ledger",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_gold_ledger_user_id",
        "gold_ledger",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_gold_ledger_user_id", table_name="gold_ledger")
    op.drop_index("ix_gold_ledger_user_created_at", table_name="gold_ledger")
    op.drop_index("ix_gold_ledger_transaction_type", table_name="gold_ledger")
    op.drop_index("ix_gold_ledger_reference", table_name="gold_ledger")
    op.drop_table("gold_ledger")

    if op.get_bind().dialect.name == "postgresql":
        op.execute(sa.text("DROP TYPE IF EXISTS goldtransactiontype"))
