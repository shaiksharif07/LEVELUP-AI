"""Repository for reusable EnemyDefinition records, CombatEncounters, logs, and reward claims."""

import uuid
from typing import TYPE_CHECKING, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.combat import (
    CombatActionLog,
    CombatEncounter,
    CombatRewardClaim,
    CombatStatusEffect,
    EncounterStatus,
    EnemyDefinition,
    EnemyType,
)

if TYPE_CHECKING:
    from app.engines.status_effect_engine import ActiveStatusEffect


class CombatRepository:
    """Data access layer for the Combat & Enemy Encounter bounded context."""

    def get_enemy_by_id(self, db: Session, enemy_id: uuid.UUID) -> Optional[EnemyDefinition]:
        return db.get(EnemyDefinition, enemy_id)

    def get_enemy_by_code(self, db: Session, code: str) -> Optional[EnemyDefinition]:
        return (
            db.execute(
                select(EnemyDefinition).where(
                    func.lower(EnemyDefinition.code) == code.strip().lower()
                )
            )
            .scalars()
            .first()
        )

    def list_enemies(
        self,
        db: Session,
        *,
        is_boss: Optional[bool] = None,
        enemy_type: Optional[EnemyType] = None,
        include_inactive: bool = False,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[EnemyDefinition], int]:
        stmt = select(EnemyDefinition)
        if not include_inactive:
            stmt = stmt.where(EnemyDefinition.is_active.is_(True))
        if is_boss is not None:
            stmt = stmt.where(EnemyDefinition.is_boss.is_(is_boss))
        if enemy_type is not None:
            stmt = stmt.where(EnemyDefinition.enemy_type == enemy_type)

        total = int(
            db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one() or 0
        )
        rows = (
            db.execute(
                stmt.order_by(EnemyDefinition.level.asc(), EnemyDefinition.name.asc())
                .offset(offset)
                .limit(limit)
            )
            .scalars()
            .all()
        )
        return list(rows), total

    def get_encounter(
        self,
        db: Session,
        encounter_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Optional[CombatEncounter]:
        stmt = (
            select(CombatEncounter)
            .options(
                selectinload(CombatEncounter.enemy),
                selectinload(CombatEncounter.action_logs),
                selectinload(CombatEncounter.status_effects),
            )
            .where(CombatEncounter.id == encounter_id)
        )
        if for_update:
            bind = db.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update()
        return db.execute(stmt).scalars().first()

    def list_encounters(
        self,
        db: Session,
        hunter_id: uuid.UUID,
        *,
        status: Optional[EncounterStatus] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[CombatEncounter], int]:
        stmt = (
            select(CombatEncounter)
            .options(selectinload(CombatEncounter.enemy))
            .where(CombatEncounter.hunter_id == hunter_id)
        )
        if status is not None:
            stmt = stmt.where(CombatEncounter.status == status)
        total = int(
            db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one() or 0
        )
        rows = (
            db.execute(
                stmt.order_by(CombatEncounter.started_at.desc(), CombatEncounter.id.desc())
                .offset(offset)
                .limit(limit)
            )
            .scalars()
            .all()
        )
        return list(rows), total

    def get_action_by_idempotency(
        self, db: Session, encounter_id: uuid.UUID, idempotency_key: str
    ) -> Optional[CombatActionLog]:
        return (
            db.execute(
                select(CombatActionLog).where(
                    CombatActionLog.encounter_id == encounter_id,
                    CombatActionLog.idempotency_key == idempotency_key,
                )
            )
            .scalars()
            .first()
        )

    def get_reward_claim(
        self, db: Session, encounter_id: uuid.UUID
    ) -> Optional[CombatRewardClaim]:
        return (
            db.execute(
                select(CombatRewardClaim).where(
                    CombatRewardClaim.encounter_id == encounter_id
                )
            )
            .scalars()
            .first()
        )

    def sync_status_effects(
        self,
        db: Session,
        encounter: CombatEncounter,
        active_effects: List["ActiveStatusEffect"],
    ) -> None:
        """Reconcile CombatStatusEffect ORM rows in-place inside the active transaction."""
        existing_by_id = {fx.id: fx for fx in (encounter.status_effects or [])}
        kept_ids: set[uuid.UUID] = set()

        for fx in active_effects:
            kept_ids.add(fx.id)
            row = existing_by_id.get(fx.id)
            if row is None:
                row = CombatStatusEffect(
                    id=fx.id,
                    encounter_id=encounter.id,
                    effect_type=fx.effect_type.value,
                    category=fx.category.value,
                    source=fx.source.value,
                    source_id=fx.source_id,
                    target=fx.target.value,
                    magnitude=float(fx.magnitude),
                    is_percentage=bool(fx.is_percentage),
                    remaining_turns=int(fx.remaining_turns),
                    max_duration=int(fx.max_duration),
                    stacks=int(fx.stacks),
                    max_stacks=int(fx.max_stacks),
                    stack_policy=fx.stack_policy.value,
                    shield_remaining=int(fx.shield_remaining),
                    applied_turn=int(fx.applied_turn),
                    last_tick_turn=fx.last_tick_turn,
                )
                db.add(row)
            else:
                row.magnitude = float(fx.magnitude)
                row.is_percentage = bool(fx.is_percentage)
                row.remaining_turns = int(fx.remaining_turns)
                row.max_duration = int(fx.max_duration)
                row.stacks = int(fx.stacks)
                row.max_stacks = int(fx.max_stacks)
                row.stack_policy = fx.stack_policy.value
                row.shield_remaining = int(fx.shield_remaining)
                row.applied_turn = int(fx.applied_turn)
                row.last_tick_turn = fx.last_tick_turn
                row.source = fx.source.value
                row.source_id = fx.source_id

        for old_id, old_row in existing_by_id.items():
            if old_id not in kept_ids:
                db.delete(old_row)
