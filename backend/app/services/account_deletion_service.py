"""Safe atomic account deletion service preserving historical records (Sprint 7 Module 3.3)."""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import or_, select, update

from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.exceptions import ConflictException, NotFoundException
from app.core.unit_of_work import AbstractUnitOfWork
from app.models.trade import Trade, TradeStatus
from app.models.user import RefreshToken, User
from app.models.user import Session as UserSession
from app.repositories.trade_repository import TradeRepository

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AccountDeletionResult:
    user_id: uuid.UUID
    cancelled_trades: int
    revoked_sessions: int
    revoked_tokens: int
    status: str = "deleted"


class AccountDeletionService:
    """Deletes a user atomically while cancelling active trades, revoking auth, and retaining history."""

    def __init__(self, trade_repository: TradeRepository | None = None) -> None:
        self.trade_repository = trade_repository or TradeRepository()

    def delete_account(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        *,
        cancel_active_trades: bool = True,
        reason: str = "user_requested",
    ) -> AccountDeletionResult:
        """
        Execute atomic account deletion inside the provided Unit of Work.

        1. Locks and validates user existence.
        2. Blocks or safely cancels PENDING trades via atomic CAS.
        3. Revokes all active sessions and refresh tokens inside the same transaction.
        4. Deletes the User row so ON DELETE SET NULL anonymizes gold_ledger,
           repair_history, and trade_history while preserving all historical data.
        5. Emits ACCOUNT_DELETED (no PII) via UoW/outbox.
        """
        now = datetime.now(timezone.utc)
        with uow:
            bind = uow.db.get_bind()
            is_pg = bind is not None and bind.dialect.name == "postgresql"

            # Lock PENDING trades FIRST to match TradeService.accept_trade() lock order
            # and prevent AB-BA deadlocks with gold_ledger FK FOR KEY SHARE on users.
            trade_stmt = (
                select(Trade)
                .where(
                    or_(
                        Trade.initiator_id == user_id,
                        Trade.counterparty_id == user_id,
                    ),
                    Trade.status == TradeStatus.PENDING,
                )
                .order_by(Trade.id.asc())
            )
            if is_pg:
                trade_stmt = trade_stmt.with_for_update()
            pending_trades = list(uow.db.execute(trade_stmt).scalars().all())

            user_stmt = select(User).where(User.id == user_id)
            if is_pg:
                user_stmt = user_stmt.with_for_update()
            user = uow.db.execute(user_stmt).scalars().first()
            if user is None:
                raise NotFoundException("User account not found.", code="USER_NOT_FOUND")

            if pending_trades and not cancel_active_trades:
                raise ConflictException(
                    f"Cannot delete account while {len(pending_trades)} active PENDING trade(s) exist.",
                    code="ACTIVE_TRADES_EXIST",
                )

            cancelled_count = 0
            for trade in pending_trades:
                if self.trade_repository.claim_pending_transition(
                    uow, trade.id, TradeStatus.CANCELLED, now
                ):
                    cancelled_count += 1
                    uow.collect_event(
                        DomainEvent(
                            event_type=EventType.TRADE_CANCELLED,
                            user_id=user_id,
                            source="AccountDeletionService",
                            data={"trade_id": str(trade.id), "reason": "account_deleted"},
                        )
                    )

            # Revoke active sessions and refresh tokens inside the same UoW (no premature commit)
            sess_res = uow.db.execute(
                update(UserSession)
                .where(UserSession.user_id == user_id, UserSession.is_revoked.is_(False))
                .values(is_revoked=True)
            )
            tok_res = uow.db.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.session_id.in_(
                        select(UserSession.id).where(UserSession.user_id == user_id)
                    ),
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            revoked_sessions = int(sess_res.rowcount or 0)  # type: ignore[attr-defined]
            revoked_tokens = int(tok_res.rowcount or 0)  # type: ignore[attr-defined]

            # Delete user row -> FK ON DELETE SET NULL anonymizes historical ledger/repair/trade records
            uow.db.delete(user)
            uow.flush()

            uow.collect_event(
                DomainEvent(
                    event_type=EventType.ACCOUNT_DELETED,
                    user_id=user_id,
                    source="AccountDeletionService",
                    data={
                        "reason": reason[:100],
                        "cancelled_trades": cancelled_count,
                        "revoked_sessions": revoked_sessions,
                        "revoked_tokens": revoked_tokens,
                    },
                )
            )
            logger.info(
                "Account deleted safely with historical retention",
                extra={
                    "component": "account_deletion",
                    "cancelled_trades": cancelled_count,
                    "revoked_sessions": revoked_sessions,
                    "revoked_tokens": revoked_tokens,
                },
            )
            return AccountDeletionResult(
                user_id=user_id,
                cancelled_trades=cancelled_count,
                revoked_sessions=revoked_sessions,
                revoked_tokens=revoked_tokens,
            )
