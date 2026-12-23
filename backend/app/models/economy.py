"""Immutable gold transaction ledger database model (Sprint 7 Module 3)."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional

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


class GoldTransactionType(str, Enum):
    CREDIT = "CREDIT"
    DEBIT = "DEBIT"
    TRANSFER_IN = "TRANSFER_IN"
    TRANSFER_OUT = "TRANSFER_OUT"
    ADJUSTMENT = "ADJUSTMENT"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class GoldLedgerEntry(Base):
    """Append-only, immutable audit ledger entry for every Profile.gold mutation."""

    __tablename__ = "gold_ledger"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_gold_ledger_amount_pos"),
        CheckConstraint("balance_before >= 0", name="ck_gold_ledger_bal_before_nonneg"),
        CheckConstraint("balance_after >= 0", name="ck_gold_ledger_bal_after_nonneg"),
        UniqueConstraint(
            "user_id",
            "idempotency_key",
            name="uq_gold_ledger_user_idempotency",
        ),
        Index("ix_gold_ledger_user_created_at", "user_id", "created_at"),
        Index("ix_gold_ledger_reference", "reference_type", "reference_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    transaction_type: Mapped[GoldTransactionType] = mapped_column(
        SQLEnum(GoldTransactionType, name="goldtransactiontype"),
        nullable=False,
        index=True,
    )
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_before: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(100), nullable=False)
    reference_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    reference_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    counterparty_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
