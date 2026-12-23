"""retain repair_history and trade_history via ON DELETE SET NULL (Sprint 7 Module 3.3)

Revision ID: 0008_historical_retention_fks
Revises: 0007_gold_ledger_retention_fk
Create Date: 2026-12-23 10:25:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0008_historical_retention_fks"
down_revision: Union[str, None] = "0007_gold_ledger_retention_fk"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SQLITE_NAMING = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
}


def _recreate_pg_fk(
    table: str,
    constraint: str,
    column: str,
    ref_table: str,
    nullable: bool,
    ondelete: str,
) -> None:
    op.drop_constraint(constraint, table, type_="foreignkey")
    op.alter_column(table, column, existing_type=sa.UUID(), nullable=nullable)
    op.create_foreign_key(
        constraint, table, ref_table, [column], ["id"], ondelete=ondelete
    )


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        _recreate_pg_fk(
            "repair_history", "repair_history_user_id_fkey", "user_id", "users", True, "SET NULL"
        )
        _recreate_pg_fk(
            "repair_history",
            "repair_history_inventory_item_id_fkey",
            "inventory_item_id",
            "inventory_items",
            True,
            "SET NULL",
        )
        _recreate_pg_fk(
            "trade_history", "trade_history_sender_id_fkey", "sender_id", "users", True, "SET NULL"
        )
        _recreate_pg_fk(
            "trade_history", "trade_history_receiver_id_fkey", "receiver_id", "users", True, "SET NULL"
        )
        _recreate_pg_fk(
            "trade_history",
            "trade_history_inventory_item_id_fkey",
            "inventory_item_id",
            "inventory_items",
            True,
            "SET NULL",
        )
        op.create_index("ix_repair_history_user_id", "repair_history", ["user_id"], unique=False)
        op.create_index("ix_trade_history_sender_id", "trade_history", ["sender_id"], unique=False)
        op.create_index("ix_trade_history_receiver_id", "trade_history", ["receiver_id"], unique=False)
    else:
        with op.batch_alter_table(
            "repair_history", recreate="always", naming_convention=_SQLITE_NAMING
        ) as batch_op:
            batch_op.drop_constraint("fk_repair_history_user_id_users", type_="foreignkey")
            batch_op.drop_constraint(
                "fk_repair_history_inventory_item_id_inventory_items", type_="foreignkey"
            )
            batch_op.alter_column("user_id", existing_type=sa.UUID(), nullable=True)
            batch_op.alter_column("inventory_item_id", existing_type=sa.UUID(), nullable=True)
            batch_op.create_foreign_key(
                "fk_repair_history_user_id_users", "users", ["user_id"], ["id"], ondelete="SET NULL"
            )
            batch_op.create_foreign_key(
                "fk_repair_history_inventory_item_id_inventory_items",
                "inventory_items",
                ["inventory_item_id"],
                ["id"],
                ondelete="SET NULL",
            )
            batch_op.create_index("ix_repair_history_user_id", ["user_id"], unique=False)

        with op.batch_alter_table(
            "trade_history", recreate="always", naming_convention=_SQLITE_NAMING
        ) as batch_op:
            batch_op.drop_constraint("fk_trade_history_sender_id_users", type_="foreignkey")
            batch_op.drop_constraint("fk_trade_history_receiver_id_users", type_="foreignkey")
            batch_op.drop_constraint(
                "fk_trade_history_inventory_item_id_inventory_items", type_="foreignkey"
            )
            batch_op.alter_column("sender_id", existing_type=sa.UUID(), nullable=True)
            batch_op.alter_column("receiver_id", existing_type=sa.UUID(), nullable=True)
            batch_op.alter_column("inventory_item_id", existing_type=sa.UUID(), nullable=True)
            batch_op.create_foreign_key(
                "fk_trade_history_sender_id_users", "users", ["sender_id"], ["id"], ondelete="SET NULL"
            )
            batch_op.create_foreign_key(
                "fk_trade_history_receiver_id_users",
                "users",
                ["receiver_id"],
                ["id"],
                ondelete="SET NULL",
            )
            batch_op.create_foreign_key(
                "fk_trade_history_inventory_item_id_inventory_items",
                "inventory_items",
                ["inventory_item_id"],
                ["id"],
                ondelete="SET NULL",
            )
            batch_op.create_index("ix_trade_history_sender_id", ["sender_id"], unique=False)
            batch_op.create_index("ix_trade_history_receiver_id", ["receiver_id"], unique=False)


def downgrade() -> None:
    conn = op.get_bind()
    checks = [
        ("repair_history", "user_id"),
        ("repair_history", "inventory_item_id"),
        ("trade_history", "sender_id"),
        ("trade_history", "receiver_id"),
        ("trade_history", "inventory_item_id"),
    ]
    blockers = []
    for table, col in checks:
        count = int(
            conn.execute(sa.text(f"SELECT COUNT(*) FROM {table} WHERE {col} IS NULL")).scalar_one()
        )
        if count > 0:
            blockers.append(f"{table}.{col}={count}")

    if blockers:
        raise RuntimeError(
            "Cannot safely downgrade 0008_historical_retention_fks: anonymized NULL references "
            f"exist ({', '.join(blockers)}). Restoring NOT NULL / ON DELETE CASCADE would delete "
            "or corrupt historical records. Archive or export those rows before attempting downgrade."
        )

    dialect = conn.dialect.name
    if dialect == "postgresql":
        op.drop_index("ix_trade_history_receiver_id", table_name="trade_history")
        op.drop_index("ix_trade_history_sender_id", table_name="trade_history")
        op.drop_index("ix_repair_history_user_id", table_name="repair_history")
        _recreate_pg_fk(
            "trade_history",
            "trade_history_inventory_item_id_fkey",
            "inventory_item_id",
            "inventory_items",
            False,
            "CASCADE",
        )
        _recreate_pg_fk(
            "trade_history", "trade_history_receiver_id_fkey", "receiver_id", "users", False, "CASCADE"
        )
        _recreate_pg_fk(
            "trade_history", "trade_history_sender_id_fkey", "sender_id", "users", False, "CASCADE"
        )
        _recreate_pg_fk(
            "repair_history",
            "repair_history_inventory_item_id_fkey",
            "inventory_item_id",
            "inventory_items",
            False,
            "CASCADE",
        )
        _recreate_pg_fk(
            "repair_history", "repair_history_user_id_fkey", "user_id", "users", False, "CASCADE"
        )
    else:
        with op.batch_alter_table(
            "repair_history", recreate="always", naming_convention=_SQLITE_NAMING
        ) as batch_op:
            batch_op.drop_index("ix_repair_history_user_id")
            batch_op.drop_constraint("fk_repair_history_user_id_users", type_="foreignkey")
            batch_op.drop_constraint(
                "fk_repair_history_inventory_item_id_inventory_items", type_="foreignkey"
            )
            batch_op.alter_column("user_id", existing_type=sa.UUID(), nullable=False)
            batch_op.alter_column("inventory_item_id", existing_type=sa.UUID(), nullable=False)
            batch_op.create_foreign_key(
                "fk_repair_history_user_id_users", "users", ["user_id"], ["id"], ondelete="CASCADE"
            )
            batch_op.create_foreign_key(
                "fk_repair_history_inventory_item_id_inventory_items",
                "inventory_items",
                ["inventory_item_id"],
                ["id"],
                ondelete="CASCADE",
            )

        with op.batch_alter_table(
            "trade_history", recreate="always", naming_convention=_SQLITE_NAMING
        ) as batch_op:
            batch_op.drop_index("ix_trade_history_receiver_id")
            batch_op.drop_index("ix_trade_history_sender_id")
            batch_op.drop_constraint("fk_trade_history_sender_id_users", type_="foreignkey")
            batch_op.drop_constraint("fk_trade_history_receiver_id_users", type_="foreignkey")
            batch_op.drop_constraint(
                "fk_trade_history_inventory_item_id_inventory_items", type_="foreignkey"
            )
            batch_op.alter_column("sender_id", existing_type=sa.UUID(), nullable=False)
            batch_op.alter_column("receiver_id", existing_type=sa.UUID(), nullable=False)
            batch_op.alter_column("inventory_item_id", existing_type=sa.UUID(), nullable=False)
            batch_op.create_foreign_key(
                "fk_trade_history_sender_id_users", "users", ["sender_id"], ["id"], ondelete="CASCADE"
            )
            batch_op.create_foreign_key(
                "fk_trade_history_receiver_id_users",
                "users",
                ["receiver_id"],
                ["id"],
                ondelete="CASCADE",
            )
            batch_op.create_foreign_key(
                "fk_trade_history_inventory_item_id_inventory_items",
                "inventory_items",
                ["inventory_item_id"],
                ["id"],
                ondelete="CASCADE",
            )
