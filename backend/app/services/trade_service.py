"""Application service for atomic player-to-player trading (Sprint 7 Module 1)."""

import uuid
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy.exc import IntegrityError

from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.core.unit_of_work import AbstractUnitOfWork
from app.models.trade import Trade, TradeStatus
from app.models.user import InventoryItem
from app.policies.trading_policy import TradingPolicy
from app.repositories.trade_repository import TradeRepository


class TradeService:
    """Orchestrates trade initiation, acceptance (atomic swap), rejection, cancellation, and queries."""

    def __init__(
        self,
        trade_repository: Optional[TradeRepository] = None,
        trading_policy: Optional[TradingPolicy] = None,
    ) -> None:
        self.repository = trade_repository or TradeRepository()
        self.trading_policy = trading_policy or TradingPolicy()

    def _validate_item_eligibility(
        self, item: InventoryItem, expected_owner_id: uuid.UUID
    ) -> None:
        if item.user_id != expected_owner_id:
            raise ForbiddenException(
                f"Item '{item.id}' does not belong to the specified trader.",
                code="ITEM_NOT_OWNED",
            )
        decision = self.trading_policy.evaluate(item)
        if not decision.granted:
            raise ValidationException(
                decision.reason or f"Item '{item.item_name}' cannot be traded.",
                code=decision.code or "ITEM_UNTRADEABLE",
            )

    @staticmethod
    def _normalize_item_ids(
        initiator_item_ids: List[uuid.UUID],
        counterparty_item_ids: List[uuid.UUID],
    ) -> Tuple[List[uuid.UUID], List[uuid.UUID]]:
        if len(set(initiator_item_ids)) != len(initiator_item_ids):
            raise ValidationException(
                "Duplicate item IDs in initiator offer.",
                code="DUPLICATE_TRADE_ITEM",
            )
        if len(set(counterparty_item_ids)) != len(counterparty_item_ids):
            raise ValidationException(
                "Duplicate item IDs in counterparty offer.",
                code="DUPLICATE_TRADE_ITEM",
            )
        overlap = set(initiator_item_ids) & set(counterparty_item_ids)
        if overlap:
            raise ValidationException(
                "An item cannot appear on both sides of the same trade.",
                code="OVERLAPPING_TRADE_ITEM",
            )
        return sorted(initiator_item_ids), sorted(counterparty_item_ids)

    def create_trade(
        self,
        uow: AbstractUnitOfWork,
        initiator_id: uuid.UUID,
        counterparty_id: uuid.UUID,
        initiator_item_ids: List[uuid.UUID],
        counterparty_item_ids: List[uuid.UUID],
        initiator_gold: int = 0,
        counterparty_gold: int = 0,
        idempotency_key: Optional[str] = None,
        message: Optional[str] = None,
    ) -> Trade:
        """Create a PENDING trade offer after validating participants, items, and initiator gold."""
        if initiator_id == counterparty_id:
            raise ValidationException(
                "You cannot initiate a trade with yourself.",
                code="SELF_TRADE_NOT_ALLOWED",
            )
        if initiator_gold < 0 or counterparty_gold < 0:
            raise ValidationException(
                "Trade currency amounts cannot be negative.",
                code="INVALID_TRADE_GOLD",
            )

        norm_init_ids, norm_cp_ids = self._normalize_item_ids(
            initiator_item_ids, counterparty_item_ids
        )
        if (
            not norm_init_ids
            and not norm_cp_ids
            and initiator_gold == 0
            and counterparty_gold == 0
        ):
            raise ValidationException(
                "A trade must include at least one item or non-zero currency amount.",
                code="EMPTY_TRADE",
            )

        with uow:
            if idempotency_key:
                existing = self.repository.get_by_idempotency_key(
                    uow, initiator_id, idempotency_key
                )
                if existing is not None:
                    raise ConflictException(
                        "A trade with this idempotency key already exists.",
                        code="TRADE_ALREADY_EXISTS",
                    )

            counterparty = self.repository.get_user(uow, counterparty_id)
            if counterparty is None or not counterparty.is_active:
                raise NotFoundException(
                    "Counterparty hunter not found or inactive.",
                    code="COUNTERPARTY_NOT_FOUND",
                )

            profiles = self.repository.get_profiles_for_update(
                uow, [initiator_id, counterparty_id]
            )
            initiator_profile = profiles.get(initiator_id)
            if initiator_profile is None:
                raise NotFoundException(
                    "Initiator profile not found.", code="PROFILE_NOT_FOUND"
                )
            if counterparty_id not in profiles:
                raise NotFoundException(
                    "Counterparty profile not found.", code="PROFILE_NOT_FOUND"
                )
            if initiator_profile.gold < initiator_gold:
                raise ValidationException(
                    "Insufficient gold balance for this trade offer.",
                    code="INSUFFICIENT_GOLD",
                )

            all_item_ids = norm_init_ids + norm_cp_ids
            items_map = self.repository.get_items_for_update(uow, all_item_ids)
            for item_id in norm_init_ids:
                item = items_map.get(item_id)
                if item is None:
                    raise NotFoundException(
                        f"Offered item '{item_id}' not found.",
                        code="ITEM_NOT_FOUND",
                    )
                self._validate_item_eligibility(item, initiator_id)

            for item_id in norm_cp_ids:
                item = items_map.get(item_id)
                if item is None:
                    raise NotFoundException(
                        f"Requested item '{item_id}' not found.",
                        code="ITEM_NOT_FOUND",
                    )
                self._validate_item_eligibility(item, counterparty_id)

            trade = Trade(
                initiator_id=initiator_id,
                counterparty_id=counterparty_id,
                initiator_gold=initiator_gold,
                counterparty_gold=counterparty_gold,
                initiator_item_ids=[str(i) for i in norm_init_ids],
                counterparty_item_ids=[str(i) for i in norm_cp_ids],
                status=TradeStatus.PENDING,
                idempotency_key=idempotency_key,
                message=message,
            )
            self.repository.save(uow, trade)
            try:
                uow.flush()
            except IntegrityError:
                raise ConflictException(
                    "A trade with this idempotency key already exists.",
                    code="TRADE_ALREADY_EXISTS",
                )

            uow.collect_event(
                DomainEvent(
                    event_type=EventType.TRADE_CREATED,
                    user_id=initiator_id,
                    source="TradeService",
                    data={
                        "trade_id": str(trade.id),
                        "counterparty_id": str(counterparty_id),
                        "initiator_gold": initiator_gold,
                        "counterparty_gold": counterparty_gold,
                    },
                )
            )
            uow.refresh(trade)
            return trade

    def accept_trade(
        self, uow: AbstractUnitOfWork, trade_id: uuid.UUID, actor_id: uuid.UUID
    ) -> Trade:
        """Atomically execute both sides of a PENDING trade with deadlock-free locking."""
        with uow:
            trade = self.repository.get_by_id(uow, trade_id, for_update=True)
            if trade is None:
                raise NotFoundException("Trade not found.", code="TRADE_NOT_FOUND")
            if trade.counterparty_id != actor_id:
                raise ForbiddenException(
                    "Only the trade counterparty can accept this trade.",
                    code="TRADE_ACCEPT_FORBIDDEN",
                )
            if trade.status != TradeStatus.PENDING:
                raise ConflictException(
                    f"Trade is already {trade.status.value} and cannot be accepted.",
                    code="TRADE_ALREADY_RESOLVED",
                )

            init_ids = [uuid.UUID(x) for x in (trade.initiator_item_ids or [])]
            cp_ids = [uuid.UUID(x) for x in (trade.counterparty_item_ids or [])]
            init_ids, cp_ids = self._normalize_item_ids(init_ids, cp_ids)

            profiles = self.repository.get_profiles_for_update(
                uow, [trade.initiator_id, trade.counterparty_id]
            )
            init_profile = profiles.get(trade.initiator_id)
            cp_profile = profiles.get(trade.counterparty_id)
            if init_profile is None or cp_profile is None:
                raise NotFoundException(
                    "One or both trader profiles are missing.",
                    code="PROFILE_NOT_FOUND",
                )
            if init_profile.gold < trade.initiator_gold:
                raise ValidationException(
                    "Initiator no longer has sufficient gold to complete this trade.",
                    code="INSUFFICIENT_GOLD",
                )
            if cp_profile.gold < trade.counterparty_gold:
                raise ValidationException(
                    "Insufficient gold balance to accept this trade.",
                    code="INSUFFICIENT_GOLD",
                )

            items_map = self.repository.get_items_for_update(uow, init_ids + cp_ids)
            init_items: List[InventoryItem] = []
            for item_id in init_ids:
                item = items_map.get(item_id)
                if item is None:
                    raise NotFoundException(
                        f"Initiator item '{item_id}' is no longer available.",
                        code="ITEM_NOT_FOUND",
                    )
                self._validate_item_eligibility(item, trade.initiator_id)
                init_items.append(item)

            cp_items: List[InventoryItem] = []
            for item_id in cp_ids:
                item = items_map.get(item_id)
                if item is None:
                    raise NotFoundException(
                        f"Counterparty item '{item_id}' is no longer available.",
                        code="ITEM_NOT_FOUND",
                    )
                self._validate_item_eligibility(item, trade.counterparty_id)
                cp_items.append(item)

            # Lock any affected containers to keep current_weight consistent
            container_ids = [
                item.container_id
                for item in (init_items + cp_items)
                if item.container_id is not None
            ]
            containers_map = self.repository.get_containers_for_update(uow, container_ids)
            now = datetime.now(timezone.utc)

            # Atomic CAS prevents double execution even when the DB ignores FOR UPDATE (e.g. SQLite)
            if not self.repository.claim_pending_transition(
                uow, trade.id, TradeStatus.ACCEPTED, now
            ):
                raise ConflictException(
                    "Trade has already been resolved and cannot be accepted.",
                    code="TRADE_ALREADY_RESOLVED",
                )

            # Transfer gold atomically
            init_profile.gold = init_profile.gold - trade.initiator_gold + trade.counterparty_gold
            cp_profile.gold = cp_profile.gold - trade.counterparty_gold + trade.initiator_gold

            # Transfer items and record trade_history entries
            for item in init_items:
                if item.container_id is not None and item.container_id in containers_map:
                    c = containers_map[item.container_id]
                    c.current_weight = max(
                        0.0, c.current_weight - (item.weight * item.quantity)
                    )
                item.user_id = trade.counterparty_id
                item.container_id = None
                item.is_favorite = False
                item.acquired_at = now
                self.repository.record_trade_history(
                    uow=uow,
                    sender_id=trade.initiator_id,
                    receiver_id=trade.counterparty_id,
                    inventory_item_id=item.id,
                )

            for item in cp_items:
                if item.container_id is not None and item.container_id in containers_map:
                    c = containers_map[item.container_id]
                    c.current_weight = max(
                        0.0, c.current_weight - (item.weight * item.quantity)
                    )
                item.user_id = trade.initiator_id
                item.container_id = None
                item.is_favorite = False
                item.acquired_at = now
                self.repository.record_trade_history(
                    uow=uow,
                    sender_id=trade.counterparty_id,
                    receiver_id=trade.initiator_id,
                    inventory_item_id=item.id,
                )

            uow.flush()

            uow.collect_event(
                DomainEvent(
                    event_type=EventType.TRADE_ACCEPTED,
                    user_id=actor_id,
                    source="TradeService",
                    data={
                        "trade_id": str(trade.id),
                        "initiator_id": str(trade.initiator_id),
                        "counterparty_id": str(trade.counterparty_id),
                        "items_transferred": len(init_items) + len(cp_items),
                    },
                )
            )
            uow.refresh(trade)
            return trade

    def reject_trade(
        self, uow: AbstractUnitOfWork, trade_id: uuid.UUID, actor_id: uuid.UUID
    ) -> Trade:
        """Reject a PENDING trade offer (counterparty only)."""
        with uow:
            trade = self.repository.get_by_id(uow, trade_id, for_update=True)
            if trade is None:
                raise NotFoundException("Trade not found.", code="TRADE_NOT_FOUND")
            if trade.counterparty_id != actor_id:
                raise ForbiddenException(
                    "Only the trade counterparty can reject this trade.",
                    code="TRADE_REJECT_FORBIDDEN",
                )
            if trade.status != TradeStatus.PENDING:
                raise ConflictException(
                    f"Trade is already {trade.status.value} and cannot be rejected.",
                    code="TRADE_ALREADY_RESOLVED",
                )
            now = datetime.now(timezone.utc)
            if not self.repository.claim_pending_transition(
                uow, trade.id, TradeStatus.REJECTED, now
            ):
                raise ConflictException(
                    "Trade has already been resolved and cannot be rejected.",
                    code="TRADE_ALREADY_RESOLVED",
                )
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.TRADE_REJECTED,
                    user_id=actor_id,
                    source="TradeService",
                    data={"trade_id": str(trade.id)},
                )
            )
            uow.refresh(trade)
            return trade

    def cancel_trade(
        self, uow: AbstractUnitOfWork, trade_id: uuid.UUID, actor_id: uuid.UUID
    ) -> Trade:
        """Cancel a PENDING trade offer (either participant)."""
        with uow:
            trade = self.repository.get_by_id(uow, trade_id, for_update=True)
            if trade is None:
                raise NotFoundException("Trade not found.", code="TRADE_NOT_FOUND")
            if actor_id not in (trade.initiator_id, trade.counterparty_id):
                raise ForbiddenException(
                    "Only trade participants can cancel this trade.",
                    code="TRADE_CANCEL_FORBIDDEN",
                )
            if trade.status != TradeStatus.PENDING:
                raise ConflictException(
                    f"Trade is already {trade.status.value} and cannot be cancelled.",
                    code="TRADE_ALREADY_RESOLVED",
                )
            now = datetime.now(timezone.utc)
            if not self.repository.claim_pending_transition(
                uow, trade.id, TradeStatus.CANCELLED, now
            ):
                raise ConflictException(
                    "Trade has already been resolved and cannot be cancelled.",
                    code="TRADE_ALREADY_RESOLVED",
                )
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.TRADE_CANCELLED,
                    user_id=actor_id,
                    source="TradeService",
                    data={"trade_id": str(trade.id)},
                )
            )
            uow.refresh(trade)
            return trade

    def get_trade(
        self, uow: AbstractUnitOfWork, trade_id: uuid.UUID, actor_id: uuid.UUID
    ) -> Trade:
        with uow:
            trade = self.repository.get_by_id(uow, trade_id)
            if trade is None:
                raise NotFoundException("Trade not found.", code="TRADE_NOT_FOUND")
            if actor_id not in (trade.initiator_id, trade.counterparty_id):
                raise ForbiddenException(
                    "You do not have permission to view this trade.",
                    code="FORBIDDEN",
                )
            return trade

    def list_trades(
        self,
        uow: AbstractUnitOfWork,
        actor_id: uuid.UUID,
        status: Optional[TradeStatus] = None,
        role: str = "all",
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[Trade], int]:
        with uow:
            return self.repository.list_trades(
                uow=uow,
                user_id=actor_id,
                status=status,
                role=role,
                offset=offset,
                limit=limit,
            )
