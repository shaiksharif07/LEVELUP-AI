"""Application service for atomic player-to-player trading (Sprint 7 Modules 1 & 2)."""

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import List, Optional, Set, Tuple, cast

from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.weight_engine import WeightEngine
from app.models.inventory import InventoryContainer
from app.models.trade import Trade, TradeStatus
from app.models.user import InventoryItem
from app.policies.inventory_capacity_policy import InventoryCapacityPolicy
from app.policies.trading_policy import TradingPolicy
from app.policies.weight_limit_policy import WeightLimitPolicy
from app.repositories.trade_repository import TradeRepository
from app.services.economy_service import EconomyService
from app.services.inventory_query_service import InventoryQueryService


class TradeService:
    """Orchestrates trade initiation, atomic acceptance (with capacity checks), rejection, cancellation, expiration, and queries."""

    def __init__(
        self,
        trade_repository: Optional[TradeRepository] = None,
        trading_policy: Optional[TradingPolicy] = None,
        capacity_policy: Optional[InventoryCapacityPolicy] = None,
        weight_policy: Optional[WeightLimitPolicy] = None,
        weight_engine: Optional[WeightEngine] = None,
        economy_service: Optional[EconomyService] = None,
    ) -> None:
        self.repository = trade_repository or TradeRepository()
        self.trading_policy = trading_policy or TradingPolicy()
        self.capacity_policy = capacity_policy or InventoryCapacityPolicy()
        self.weight_policy = weight_policy or WeightLimitPolicy()
        self.weight_engine = weight_engine or WeightEngine()
        self.economy_service = economy_service or EconomyService()

    @staticmethod
    def _is_expired(trade: Trade, now: datetime) -> bool:
        if trade.expires_at is None:
            return False
        expires = trade.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        ref = now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now
        return expires <= ref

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

    def _validate_receiver_capacity(
        self,
        uow: AbstractUnitOfWork,
        receiver_id: uuid.UUID,
        outgoing_ids: Set[uuid.UUID],
        incoming_items: List[InventoryItem],
        label: str,
    ) -> None:
        """Validate post-trade slot and weight capacity for a participant using existing policies."""
        if not incoming_items:
            return

        current_items = self.repository.list_user_inventory_for_update(uow, receiver_id)
        remaining_items = [item for item in current_items if item.id not in outgoing_ids]

        primary_container = self.repository.get_primary_container_for_update(
            uow, receiver_id
        )
        max_slots = (
            primary_container.slot_capacity
            if primary_container is not None
            else InventoryQueryService.DEFAULT_MAX_SLOTS
        )
        max_weight = (
            primary_container.max_weight
            if primary_container is not None
            else InventoryQueryService.DEFAULT_MAX_WEIGHT
        )

        current_weight = self.weight_engine.calculate_total_weight(remaining_items)
        incoming_weight = self.weight_engine.calculate_total_weight(incoming_items)

        # Lightweight snapshot avoids attaching ORM back-references onto live InventoryItem rows
        snapshot = cast(
            InventoryContainer,
            SimpleNamespace(
                name=f"{label} Inventory",
                slot_capacity=max_slots,
                max_weight=max_weight,
                current_weight=current_weight,
                items=remaining_items,
            ),
        )

        slot_decision = self.capacity_policy.evaluate(snapshot, len(incoming_items))
        if not slot_decision.granted:
            raise ConflictException(
                slot_decision.reason or f"{label} inventory slot capacity exceeded.",
                code="INVENTORY_CAPACITY_EXCEEDED",
            )

        weight_decision = self.weight_policy.evaluate(snapshot, incoming_weight)
        if not weight_decision.granted:
            raise ConflictException(
                weight_decision.reason or f"{label} inventory weight capacity exceeded.",
                code="WEIGHT_CAPACITY_EXCEEDED",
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

    def _transition_expired_and_commit(
        self, uow: AbstractUnitOfWork, trade: Trade, now: datetime
    ) -> None:
        if self.repository.claim_pending_transition(
            uow, trade.id, TradeStatus.EXPIRED, now
        ):
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.TRADE_EXPIRED,
                    user_id=trade.initiator_id,
                    source="TradeService",
                    data={"trade_id": str(trade.id)},
                )
            )
        uow.commit()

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
        expires_in_seconds: Optional[int] = None,
    ) -> Trade:
        """Create a PENDING trade offer with an expiration timestamp."""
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

        now = datetime.now(timezone.utc)
        ttl_seconds = (
            expires_in_seconds
            if expires_in_seconds is not None
            else max(1, settings.TRADE_EXPIRATION_HOURS) * 3600
        )
        expires_at = now + timedelta(seconds=ttl_seconds)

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
                expires_at=expires_at,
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
                        "expires_at": expires_at.isoformat(),
                    },
                )
            )
            uow.refresh(trade)
            return trade

    def accept_trade(
        self,
        uow: AbstractUnitOfWork,
        trade_id: uuid.UUID,
        actor_id: uuid.UUID,
        now: Optional[datetime] = None,
    ) -> Trade:
        """Atomically execute both sides of a PENDING trade with capacity checks and deadlock-free locks."""
        current_time = now or datetime.now(timezone.utc)
        expired_during_check = False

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
            if self._is_expired(trade, current_time):
                self._transition_expired_and_commit(uow, trade, current_time)
                expired_during_check = True
            else:
                init_ids = [uuid.UUID(x) for x in (trade.initiator_item_ids or [])]
                cp_ids = [uuid.UUID(x) for x in (trade.counterparty_item_ids or [])]
                init_ids, cp_ids = self._normalize_item_ids(init_ids, cp_ids)

                # Deterministic lock ordering: profiles ASC, then inventories/items ASC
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

                # Validate both participants' inventory capacity in deterministic user_id ASC order
                participant_checks = sorted(
                    [
                        (trade.initiator_id, set(init_ids), cp_items, "Initiator"),
                        (trade.counterparty_id, set(cp_ids), init_items, "Counterparty"),
                    ],
                    key=lambda entry: entry[0],
                )
                for p_id, outgoing_ids, incoming, label in participant_checks:
                    self._validate_receiver_capacity(
                        uow=uow,
                        receiver_id=p_id,
                        outgoing_ids=outgoing_ids,
                        incoming_items=incoming,
                        label=label,
                    )

                # Lock affected containers to keep current_weight consistent
                container_ids = [
                    item.container_id
                    for item in (init_items + cp_items)
                    if item.container_id is not None
                ]
                containers_map = self.repository.get_containers_for_update(
                    uow, container_ids
                )

                # Atomic CAS prevents double execution across both SQLite and PostgreSQL
                if not self.repository.claim_pending_transition(
                    uow, trade.id, TradeStatus.ACCEPTED, current_time
                ):
                    raise ConflictException(
                        "Trade has already been resolved and cannot be accepted.",
                        code="TRADE_ALREADY_RESOLVED",
                    )

                # Transfer gold atomically through centralized EconomyService (writes immutable gold_ledger)
                if trade.initiator_gold > 0:
                    self.economy_service.transfer_gold(
                        uow=uow,
                        sender_id=trade.initiator_id,
                        receiver_id=trade.counterparty_id,
                        amount=trade.initiator_gold,
                        reason="trade_settlement",
                        reference_type="trade",
                        reference_id=str(trade.id),
                        idempotency_key=f"trade:{trade.id}:init_to_cp",
                        manage_uow=False,
                    )
                if trade.counterparty_gold > 0:
                    self.economy_service.transfer_gold(
                        uow=uow,
                        sender_id=trade.counterparty_id,
                        receiver_id=trade.initiator_id,
                        amount=trade.counterparty_gold,
                        reason="trade_settlement",
                        reference_type="trade",
                        reference_id=str(trade.id),
                        idempotency_key=f"trade:{trade.id}:cp_to_init",
                        manage_uow=False,
                    )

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
                    item.acquired_at = current_time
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
                    item.acquired_at = current_time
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

        if expired_during_check:
            raise ConflictException(
                "Trade has expired and can no longer be accepted.",
                code="TRADE_EXPIRED",
            )
        raise ConflictException("Trade has already been resolved.", code="TRADE_ALREADY_RESOLVED")

    def reject_trade(
        self,
        uow: AbstractUnitOfWork,
        trade_id: uuid.UUID,
        actor_id: uuid.UUID,
        now: Optional[datetime] = None,
    ) -> Trade:
        """Reject a PENDING trade offer (counterparty only)."""
        current_time = now or datetime.now(timezone.utc)
        expired_during_check = False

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
            if self._is_expired(trade, current_time):
                self._transition_expired_and_commit(uow, trade, current_time)
                expired_during_check = True
            else:
                if not self.repository.claim_pending_transition(
                    uow, trade.id, TradeStatus.REJECTED, current_time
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

        if expired_during_check:
            raise ConflictException(
                "Trade has expired and can no longer be rejected.",
                code="TRADE_EXPIRED",
            )
        raise ConflictException("Trade has already been resolved.", code="TRADE_ALREADY_RESOLVED")

    def cancel_trade(
        self,
        uow: AbstractUnitOfWork,
        trade_id: uuid.UUID,
        actor_id: uuid.UUID,
        now: Optional[datetime] = None,
    ) -> Trade:
        """Cancel a PENDING trade offer (either participant)."""
        current_time = now or datetime.now(timezone.utc)
        expired_during_check = False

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
            if self._is_expired(trade, current_time):
                self._transition_expired_and_commit(uow, trade, current_time)
                expired_during_check = True
            else:
                if not self.repository.claim_pending_transition(
                    uow, trade.id, TradeStatus.CANCELLED, current_time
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

        if expired_during_check:
            raise ConflictException(
                "Trade has expired and can no longer be cancelled.",
                code="TRADE_EXPIRED",
            )
        raise ConflictException("Trade has already been resolved.", code="TRADE_ALREADY_RESOLVED")

    def expire_due_trades(
        self,
        uow: AbstractUnitOfWork,
        now: Optional[datetime] = None,
        limit: int = 100,
    ) -> int:
        """Idempotently expire all PENDING trades whose ``expires_at`` has passed."""
        current_time = now or datetime.now(timezone.utc)
        with uow:
            expired_trades = self.repository.expire_due_trades(
                uow, now=current_time, limit=limit
            )
            for trade in expired_trades:
                uow.collect_event(
                    DomainEvent(
                        event_type=EventType.TRADE_EXPIRED,
                        user_id=trade.initiator_id,
                        source="TradeService",
                        data={"trade_id": str(trade.id)},
                    )
                )
            return len(expired_trades)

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
