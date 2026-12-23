"""Centralized Economy Service managing Profile.gold and immutable gold_ledger (Sprint 7 Module 3)."""

import logging
import uuid
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.exc import IntegrityError

from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.exceptions import (
    ConflictException,
    NotFoundException,
    ValidationException,
)
from app.core.unit_of_work import AbstractUnitOfWork
from app.models.economy import GoldLedgerEntry, GoldTransactionType
from app.repositories.economy_repository import EconomyRepository

logger = logging.getLogger(__name__)

MAX_SINGLE_TRANSACTION_GOLD = 1_000_000_000


class EconomyService:
    """Authoritative service for all gold balance queries, credits, debits, and transfers."""

    def __init__(
        self,
        economy_repository: Optional[EconomyRepository] = None,
        max_transaction_amount: int = MAX_SINGLE_TRANSACTION_GOLD,
    ) -> None:
        self.repository = economy_repository or EconomyRepository()
        self.max_transaction_amount = max_transaction_amount

    def _validate_amount(self, amount: int) -> None:
        if amount <= 0:
            raise ValidationException(
                "Gold transaction amount must be positive.",
                code="INVALID_GOLD_AMOUNT",
            )
        if amount > self.max_transaction_amount:
            raise ValidationException(
                f"Gold transaction amount exceeds maximum allowed limit ({self.max_transaction_amount}).",
                code="GOLD_LIMIT_EXCEEDED",
            )

    @staticmethod
    def _validate_idempotency_match(
        existing: GoldLedgerEntry,
        *,
        expected_type: GoldTransactionType,
        expected_amount: int,
        expected_reason: str,
        expected_counterparty: Optional[uuid.UUID] = None,
    ) -> GoldLedgerEntry:
        if (
            existing.transaction_type != expected_type
            or existing.amount != expected_amount
            or existing.reason != expected_reason
            or existing.counterparty_user_id != expected_counterparty
        ):
            raise ConflictException(
                "Idempotency key was already used with conflicting transaction details.",
                code="IDEMPOTENCY_KEY_CONFLICT",
            )
        return existing

    def get_balance(self, uow: AbstractUnitOfWork, user_id: uuid.UUID) -> int:
        with uow:
            profile = self.repository.get_profile(uow, user_id)
            if profile is None:
                raise NotFoundException(
                    "Hunter profile not found.", code="PROFILE_NOT_FOUND"
                )
            return int(profile.gold)

    def _execute_credit(
        self,
        uow: AbstractUnitOfWork,
        *,
        user_id: uuid.UUID,
        amount: int,
        reason: str,
        tx_type: GoldTransactionType,
        reference_type: Optional[str],
        reference_id: Optional[str],
        idempotency_key: Optional[str],
        metadata: Optional[Dict[str, Any]],
        counterparty_user_id: Optional[uuid.UUID] = None,
        emit_event: bool = True,
    ) -> GoldLedgerEntry:
        if idempotency_key:
            existing = self.repository.get_by_idempotency_key(
                uow, user_id, idempotency_key
            )
            if existing is not None:
                return self._validate_idempotency_match(
                    existing,
                    expected_type=tx_type,
                    expected_amount=amount,
                    expected_reason=reason,
                    expected_counterparty=counterparty_user_id,
                )

        # Ensure profile exists and lock deterministically on PostgreSQL
        self.repository.get_profile(uow, user_id, for_update=True)
        balance_after = self.repository.atomic_credit(uow, user_id, amount)
        if balance_after is None:
            raise NotFoundException(
                "Hunter profile not found.", code="PROFILE_NOT_FOUND"
            )
        balance_before = balance_after - amount

        entry = GoldLedgerEntry(
            user_id=user_id,
            transaction_type=tx_type,
            amount=amount,
            balance_before=balance_before,
            balance_after=balance_after,
            reason=reason[:100],
            reference_type=reference_type[:50] if reference_type else None,
            reference_id=reference_id[:128] if reference_id else None,
            counterparty_user_id=counterparty_user_id,
            idempotency_key=idempotency_key[:128] if idempotency_key else None,
            metadata_json=dict(metadata or {}),
        )
        self.repository.append_entry(uow, entry)
        uow.flush()

        if emit_event:
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GOLD_CREDITED,
                    user_id=user_id,
                    source="EconomyService",
                    data={
                        "ledger_entry_id": str(entry.id),
                        "transaction_type": tx_type.value,
                        "amount": amount,
                        "balance_after": balance_after,
                        "reason": entry.reason,
                        "reference_type": entry.reference_type,
                        "reference_id": entry.reference_id,
                    },
                )
            )
        logger.info(
            "Gold credited",
            extra={
                "component": "economy",
                "user_id": str(user_id),
                "amount": amount,
                "reason": entry.reason,
                "tx_type": tx_type.value,
            },
        )
        return entry

    def _execute_debit(
        self,
        uow: AbstractUnitOfWork,
        *,
        user_id: uuid.UUID,
        amount: int,
        reason: str,
        tx_type: GoldTransactionType,
        reference_type: Optional[str],
        reference_id: Optional[str],
        idempotency_key: Optional[str],
        metadata: Optional[Dict[str, Any]],
        counterparty_user_id: Optional[uuid.UUID] = None,
        emit_event: bool = True,
    ) -> GoldLedgerEntry:
        if idempotency_key:
            existing = self.repository.get_by_idempotency_key(
                uow, user_id, idempotency_key
            )
            if existing is not None:
                return self._validate_idempotency_match(
                    existing,
                    expected_type=tx_type,
                    expected_amount=amount,
                    expected_reason=reason,
                    expected_counterparty=counterparty_user_id,
                )

        profile = self.repository.get_profile(uow, user_id, for_update=True)
        if profile is None:
            raise NotFoundException(
                "Hunter profile not found.", code="PROFILE_NOT_FOUND"
            )

        balance_after = self.repository.atomic_debit(uow, user_id, amount)
        if balance_after is None:
            raise ValidationException(
                "Insufficient gold balance for this transaction.",
                code="INSUFFICIENT_GOLD",
            )
        balance_before = balance_after + amount

        entry = GoldLedgerEntry(
            user_id=user_id,
            transaction_type=tx_type,
            amount=amount,
            balance_before=balance_before,
            balance_after=balance_after,
            reason=reason[:100],
            reference_type=reference_type[:50] if reference_type else None,
            reference_id=reference_id[:128] if reference_id else None,
            counterparty_user_id=counterparty_user_id,
            idempotency_key=idempotency_key[:128] if idempotency_key else None,
            metadata_json=dict(metadata or {}),
        )
        self.repository.append_entry(uow, entry)
        uow.flush()

        if emit_event:
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GOLD_DEBITED,
                    user_id=user_id,
                    source="EconomyService",
                    data={
                        "ledger_entry_id": str(entry.id),
                        "transaction_type": tx_type.value,
                        "amount": amount,
                        "balance_after": balance_after,
                        "reason": entry.reason,
                        "reference_type": entry.reference_type,
                        "reference_id": entry.reference_id,
                    },
                )
            )
        logger.info(
            "Gold debited",
            extra={
                "component": "economy",
                "user_id": str(user_id),
                "amount": amount,
                "reason": entry.reason,
                "tx_type": tx_type.value,
            },
        )
        return entry

    def credit_gold(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        amount: int,
        reason: str,
        *,
        transaction_type: GoldTransactionType = GoldTransactionType.CREDIT,
        reference_type: Optional[str] = None,
        reference_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        manage_uow: bool = True,
    ) -> GoldLedgerEntry:
        """Atomically credit gold and append an immutable ledger entry."""
        self._validate_amount(amount)
        if not manage_uow:
            return self._execute_credit(
                uow,
                user_id=user_id,
                amount=amount,
                reason=reason,
                tx_type=transaction_type,
                reference_type=reference_type,
                reference_id=reference_id,
                idempotency_key=idempotency_key,
                metadata=metadata,
            )

        try:
            with uow:
                entry = self._execute_credit(
                    uow,
                    user_id=user_id,
                    amount=amount,
                    reason=reason,
                    tx_type=transaction_type,
                    reference_type=reference_type,
                    reference_id=reference_id,
                    idempotency_key=idempotency_key,
                    metadata=metadata,
                )
                uow.refresh(entry)
                return entry
        except IntegrityError:
            if not idempotency_key:
                raise
            with uow:
                existing = self.repository.get_by_idempotency_key(
                    uow, user_id, idempotency_key
                )
                if existing is None:
                    raise ConflictException(
                        "Concurrent gold transaction conflict.",
                        code="IDEMPOTENCY_KEY_CONFLICT",
                    )
                return self._validate_idempotency_match(
                    existing,
                    expected_type=transaction_type,
                    expected_amount=amount,
                    expected_reason=reason,
                )

    def debit_gold(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        amount: int,
        reason: str,
        *,
        transaction_type: GoldTransactionType = GoldTransactionType.DEBIT,
        reference_type: Optional[str] = None,
        reference_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        manage_uow: bool = True,
    ) -> GoldLedgerEntry:
        """Atomically debit gold (enforcing non-negative balance) and append ledger entry."""
        self._validate_amount(amount)
        if not manage_uow:
            return self._execute_debit(
                uow,
                user_id=user_id,
                amount=amount,
                reason=reason,
                tx_type=transaction_type,
                reference_type=reference_type,
                reference_id=reference_id,
                idempotency_key=idempotency_key,
                metadata=metadata,
            )

        try:
            with uow:
                entry = self._execute_debit(
                    uow,
                    user_id=user_id,
                    amount=amount,
                    reason=reason,
                    tx_type=transaction_type,
                    reference_type=reference_type,
                    reference_id=reference_id,
                    idempotency_key=idempotency_key,
                    metadata=metadata,
                )
                uow.refresh(entry)
                return entry
        except IntegrityError:
            if not idempotency_key:
                raise
            with uow:
                existing = self.repository.get_by_idempotency_key(
                    uow, user_id, idempotency_key
                )
                if existing is None:
                    raise ConflictException(
                        "Concurrent gold transaction conflict.",
                        code="IDEMPOTENCY_KEY_CONFLICT",
                    )
                return self._validate_idempotency_match(
                    existing,
                    expected_type=transaction_type,
                    expected_amount=amount,
                    expected_reason=reason,
                )

    def _execute_transfer(
        self,
        uow: AbstractUnitOfWork,
        *,
        sender_id: uuid.UUID,
        receiver_id: uuid.UUID,
        amount: int,
        reason: str,
        reference_type: Optional[str],
        reference_id: Optional[str],
        idempotency_key: Optional[str],
        metadata: Optional[Dict[str, Any]],
    ) -> Tuple[GoldLedgerEntry, GoldLedgerEntry]:
        out_key = f"{idempotency_key}:out" if idempotency_key else None
        in_key = f"{idempotency_key}:in" if idempotency_key else None

        if out_key and in_key:
            existing_out = self.repository.get_by_idempotency_key(
                uow, sender_id, out_key
            )
            existing_in = self.repository.get_by_idempotency_key(
                uow, receiver_id, in_key
            )
            if existing_out is not None and existing_in is not None:
                self._validate_idempotency_match(
                    existing_out,
                    expected_type=GoldTransactionType.TRANSFER_OUT,
                    expected_amount=amount,
                    expected_reason=reason,
                    expected_counterparty=receiver_id,
                )
                self._validate_idempotency_match(
                    existing_in,
                    expected_type=GoldTransactionType.TRANSFER_IN,
                    expected_amount=amount,
                    expected_reason=reason,
                    expected_counterparty=sender_id,
                )
                return existing_out, existing_in
            if existing_out is not None or existing_in is not None:
                raise ConflictException(
                    "Idempotency key was already used with conflicting transfer state.",
                    code="IDEMPOTENCY_KEY_CONFLICT",
                )

        # Deterministic lock ordering prevents deadlocks across concurrent opposite transfers
        profiles = self.repository.get_profiles_for_update(uow, [sender_id, receiver_id])
        if sender_id not in profiles or receiver_id not in profiles:
            raise NotFoundException(
                "One or both hunter profiles not found.",
                code="PROFILE_NOT_FOUND",
            )

        out_entry = self._execute_debit(
            uow,
            user_id=sender_id,
            amount=amount,
            reason=reason,
            tx_type=GoldTransactionType.TRANSFER_OUT,
            reference_type=reference_type,
            reference_id=reference_id,
            idempotency_key=out_key,
            metadata=metadata,
            counterparty_user_id=receiver_id,
            emit_event=False,
        )
        in_entry = self._execute_credit(
            uow,
            user_id=receiver_id,
            amount=amount,
            reason=reason,
            tx_type=GoldTransactionType.TRANSFER_IN,
            reference_type=reference_type,
            reference_id=reference_id,
            idempotency_key=in_key,
            metadata=metadata,
            counterparty_user_id=sender_id,
            emit_event=False,
        )

        uow.collect_event(
            DomainEvent(
                event_type=EventType.GOLD_TRANSFERRED,
                user_id=sender_id,
                source="EconomyService",
                data={
                    "sender_id": str(sender_id),
                    "receiver_id": str(receiver_id),
                    "amount": amount,
                    "reason": reason[:100],
                    "out_entry_id": str(out_entry.id),
                    "in_entry_id": str(in_entry.id),
                    "reference_type": reference_type,
                    "reference_id": reference_id,
                },
            )
        )
        return out_entry, in_entry

    def transfer_gold(
        self,
        uow: AbstractUnitOfWork,
        sender_id: uuid.UUID,
        receiver_id: uuid.UUID,
        amount: int,
        reason: str,
        *,
        reference_type: Optional[str] = None,
        reference_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        manage_uow: bool = True,
    ) -> Tuple[GoldLedgerEntry, GoldLedgerEntry]:
        """Atomically transfer gold between two players with deterministic row locking."""
        if sender_id == receiver_id:
            raise ValidationException(
                "Sender and receiver cannot be the same hunter.",
                code="SELF_TRANSFER_NOT_ALLOWED",
            )
        self._validate_amount(amount)

        if not manage_uow:
            return self._execute_transfer(
                uow,
                sender_id=sender_id,
                receiver_id=receiver_id,
                amount=amount,
                reason=reason,
                reference_type=reference_type,
                reference_id=reference_id,
                idempotency_key=idempotency_key,
                metadata=metadata,
            )

        try:
            with uow:
                out_entry, in_entry = self._execute_transfer(
                    uow,
                    sender_id=sender_id,
                    receiver_id=receiver_id,
                    amount=amount,
                    reason=reason,
                    reference_type=reference_type,
                    reference_id=reference_id,
                    idempotency_key=idempotency_key,
                    metadata=metadata,
                )
                uow.refresh(out_entry)
                uow.refresh(in_entry)
                return out_entry, in_entry
        except IntegrityError:
            if not idempotency_key:
                raise
            with uow:
                out_entry = self.repository.get_by_idempotency_key(
                    uow, sender_id, f"{idempotency_key}:out"
                )
                in_entry = self.repository.get_by_idempotency_key(
                    uow, receiver_id, f"{idempotency_key}:in"
                )
                if out_entry is None or in_entry is None:
                    raise ConflictException(
                        "Concurrent gold transfer conflict.",
                        code="IDEMPOTENCY_KEY_CONFLICT",
                    )
                self._validate_idempotency_match(
                    out_entry,
                    expected_type=GoldTransactionType.TRANSFER_OUT,
                    expected_amount=amount,
                    expected_reason=reason,
                    expected_counterparty=receiver_id,
                )
                self._validate_idempotency_match(
                    in_entry,
                    expected_type=GoldTransactionType.TRANSFER_IN,
                    expected_amount=amount,
                    expected_reason=reason,
                    expected_counterparty=sender_id,
                )
                return out_entry, in_entry

    def admin_adjust_gold(
        self,
        uow: AbstractUnitOfWork,
        target_user_id: uuid.UUID,
        admin_id: uuid.UUID,
        amount: int,
        direction: str,
        reason: str,
        idempotency_key: Optional[str] = None,
    ) -> GoldLedgerEntry:
        """ADMIN compensating balance adjustment persisted as an immutable ADJUSTMENT entry."""
        metadata = {"adjusted_by_admin_id": str(admin_id), "direction": direction}
        if direction == "credit":
            return self.credit_gold(
                uow,
                target_user_id,
                amount,
                reason,
                transaction_type=GoldTransactionType.ADJUSTMENT,
                reference_type="admin_adjustment",
                reference_id=str(admin_id),
                idempotency_key=idempotency_key,
                metadata=metadata,
            )
        if direction == "debit":
            return self.debit_gold(
                uow,
                target_user_id,
                amount,
                reason,
                transaction_type=GoldTransactionType.ADJUSTMENT,
                reference_type="admin_adjustment",
                reference_id=str(admin_id),
                idempotency_key=idempotency_key,
                metadata=metadata,
            )
        raise ValidationException(
            "Adjustment direction must be 'credit' or 'debit'.",
            code="INVALID_ADJUSTMENT_DIRECTION",
        )

    def list_transactions(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        transaction_type: Optional[GoldTransactionType] = None,
        reason: Optional[str] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[GoldLedgerEntry], int]:
        with uow:
            return self.repository.list_entries(
                uow=uow,
                user_id=user_id,
                transaction_type=transaction_type,
                reason=reason,
                offset=offset,
                limit=limit,
            )
