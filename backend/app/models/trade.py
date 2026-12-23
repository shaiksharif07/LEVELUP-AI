"""Player-to-player trade offer database model (Sprint 7 Module 1)."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class TradeStatus(str, Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Trade(Base):
    """Atomic player-to-player trade offer exchanged in a single transaction on accept."""

    __tablename__ = "trades"
    __table_args__ = (
        CheckConstraint(
            "initiator_id <> counterparty_id",
            name="ck_trade_no_self_trade",
        ),
        CheckConstraint("initiator_gold >= 0", name="ck_trade_initiator_gold_nonneg"),
        CheckConstraint(
            "counterparty_gold >= 0",
            name="ck_trade_counterparty_gold_nonneg",
        ),
        UniqueConstraint(
            "initiator_id",
            "idempotency_key",
            name="uq_trade_initiator_idempotency",
        ),
        Index("ix_trades_initiator_status", "initiator_id", "status"),
        Index("ix_trades_counterparty_status", "counterparty_id", "status"),
        Index("ix_trades_status_expires_at", "status", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    initiator_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    counterparty_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    initiator_gold: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    counterparty_gold: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    initiator_item_ids: Mapped[List[str]] = mapped_column(
        JSON, default=list, nullable=False
    )
    counterparty_item_ids: Mapped[List[str]] = mapped_column(
        JSON, default=list, nullable=False
    )
    status: Mapped[TradeStatus] = mapped_column(
        SQLEnum(TradeStatus, name="tradestatus"),
        default=TradeStatus.PENDING,
        nullable=False,
        index=True,
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    message: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
