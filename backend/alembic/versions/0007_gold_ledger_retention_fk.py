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
        naming = {
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
        }
        fk_name = "fk_gold_ledger_user_id_users"
        with op.batch_alter_table(
            "gold_ledger", recreate="always", naming_convention=naming
        ) as batch_op:
            batch_op.drop_constraint(fk_name, type_="foreignkey")
            batch_op.alter_column(
                "user_id",
                existing_type=sa.UUID(),
                nullable=True,
            )
            batch_op.create_foreign_key(
                fk_name, "users", ["user_id"], ["id"], ondelete="SET NULL"
            )


def downgrade() -> None:
    conn = op.get_bind()
    dialect = conn.dialect.name
    # Never delete anonymized financial records to force a downgrade.
    null_count = int(
        conn.execute(
            sa.text("SELECT COUNT(*) FROM gold_ledger WHERE user_id IS NULL")
        ).scalar_one()
    )
    if null_count > 0:
        raise RuntimeError(
            f"Cannot safely downgrade 0007_gold_ledger_retention_fk: {null_count} anonymized "
            "gold_ledger row(s) have user_id IS NULL. Restoring NOT NULL / ON DELETE CASCADE "
            "would delete or corrupt immutable financial history. Export or archive those rows "
            "under an approved retention procedure before attempting downgrade."
        )

    if dialect == "postgresql":
        op.drop_constraint(
            "gold_ledger_user_id_fkey", "gold_ledger", type_="foreignkey"
        )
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
        naming = {
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
        }
        fk_name = "fk_gold_ledger_user_id_users"
        with op.batch_alter_table(
            "gold_ledger", recreate="always", naming_convention=naming
        ) as batch_op:
            batch_op.drop_constraint(fk_name, type_="foreignkey")
            batch_op.alter_column(
                "user_id",
                existing_type=sa.UUID(),
                nullable=False,
            )
            batch_op.create_foreign_key(
                fk_name, "users", ["user_id"], ["id"], ondelete="CASCADE"
            )
