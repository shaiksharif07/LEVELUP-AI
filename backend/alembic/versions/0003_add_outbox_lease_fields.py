"""add lease recovery fields to outbox_events (ADR-015)

Revision ID: 0003_add_outbox_lease_fields
Revises: 0002_add_outbox_events
Create Date: 2026-12-22 23:20:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_add_outbox_lease_fields"
down_revision: Union[str, None] = "0002_add_outbox_events"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "outbox_events",
        sa.Column("locked_by", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        op.f("ix_outbox_events_lease_expires_at"),
        "outbox_events",
        ["lease_expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_outbox_events_status_lease_expires_at",
        "outbox_events",
        ["status", "lease_expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_outbox_events_status_lease_expires_at", table_name="outbox_events"
    )
    op.drop_index(
        op.f("ix_outbox_events_lease_expires_at"), table_name="outbox_events"
    )
    op.drop_column("outbox_events", "lease_expires_at")
    op.drop_column("outbox_events", "locked_at")
    op.drop_column("outbox_events", "locked_by")
