"""retain gold_ledger entries via ON DELETE SET NULL on user deletion (Sprint 7 Module 3.1)

Revision ID: 0007_gold_ledger_retention_fk
Revises: 0006_add_gold_ledger
Create Date: 2026-12-23 10:05:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0007_gold_ledger_retention_fk"
down_revision: Union[str, None] = "0006_add_gold_ledger"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.drop_constraint(
            "gold_ledger_user_id_fkey", "gold_ledger", type_="foreignkey"
        )
        op.alter_column(
            "gold_ledger",
            "user_id",
            existing_type=sa.UUID(),
            nullable=True,
        )
        op.create_foreign_key(
            "gold_ledger_user_id_fkey",
            "gold_ledger",
            "users",
            ["user_id"],
            ["id"],
            ondelete="SET NULL",
        )
    else:
        with op.batch_alter_table("gold_ledger", recreate="always") as batch_op:
            batch_op.alter_column(
                "user_id",
                existing_type=sa.UUID(),
                nullable=True,
            )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    # Note: remove anonymized rows with NULL user_id only if strictly reverting schema
    if dialect == "postgresql":
        op.drop_constraint(
            "gold_ledger_user_id_fkey", "gold_ledger", type_="foreignkey"
        )
        op.execute(sa.text("DELETE FROM gold_ledger WHERE user_id IS NULL"))
        op.alter_column(
            "gold_ledger",
            "user_id",
            existing_type=sa.UUID(),
            nullable=False,
        )
        op.create_foreign_key(
            "gold_ledger_user_id_fkey",
            "gold_ledger",
            "users",
            ["user_id"],
            ["id"],
            ondelete="CASCADE",
        )
    else:
        op.execute(sa.text("DELETE FROM gold_ledger WHERE user_id IS NULL"))
        with op.batch_alter_table("gold_ledger", recreate="always") as batch_op:
            batch_op.alter_column(
                "user_id",
                existing_type=sa.UUID(),
                nullable=False,
            )
