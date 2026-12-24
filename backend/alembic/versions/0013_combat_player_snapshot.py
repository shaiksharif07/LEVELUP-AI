"""add immutable player_stats_snapshot to combat_encounters (Sprint 8 Module 2)

Revision ID: 0013_combat_player_snapshot
Revises: 0012_combat_and_encounters
Create Date: 2026-12-24 09:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0013_combat_player_snapshot"
down_revision: Union[str, None] = "0012_combat_and_encounters"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("combat_encounters") as batch_op:
        batch_op.add_column(
            sa.Column("player_stats_snapshot", sa.JSON(), nullable=True)
        )


def downgrade() -> None:
    bind = op.get_bind()
    populated = int(
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM combat_encounters "
                "WHERE player_stats_snapshot IS NOT NULL"
            )
        ).scalar()
        or 0
    )
    if populated > 0:
        raise RuntimeError(
            f"Cannot safely downgrade 0013_combat_player_snapshot: {populated} "
            "combat encounter(s) contain player_stats_snapshot data. "
            "Export or archive snapshots before downgrading."
        )
    with op.batch_alter_table("combat_encounters") as batch_op:
        batch_op.drop_column("player_stats_snapshot")
