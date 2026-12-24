"""Server-authoritative Combat & Enemy Encounter service (Sprint 8 Modules 1–3)."""

import hashlib
import logging
import math
import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.combat_engine import CombatEngine, CombatParticipant
from app.engines.equipment_engine import EquipmentEngine
from app.engines.reward_engine import RewardCommand, RewardEngine, RewardSource
from app.engines.skill_engine import SkillEngine
from app.engines.stat_calculation_engine import StatCalculationEngine
from app.engines.status_effect_engine import (
    ActiveStatusEffect,
    StackPolicy,
    StatusEffectCategory,
    StatusEffectEngine,
    StatusEffectSource,
    StatusEffectSpec,
    StatusEffectTarget,
    StatusEffectType,
)
from app.models.combat import (
    CombatActionLog,
    CombatActionType,
    CombatEncounter,
    CombatRewardClaim,
    EncounterStatus,
    EnemyDefinition,
    EnemyType,
)
from app.models.dungeon import DungeonRaid, DungeonRaidStatus
from app.models.equipment import Equipment, EquipmentSlot
from app.models.hunter import AttributeType, HunterAttributeModel
from app.models.quest import RewardType
from app.models.user import InventoryItem, Profile, User
from app.repositories.combat_repository import CombatRepository
from app.repositories.equipment_repository import (
    EquipmentRepository,
    SQLAlchemyEquipmentRepository,
)
from app.repositories.skill_repository import SkillRepository, SQLAlchemySkillRepository
from app.schemas.combat import (
    CombatActionLogSchema,
    CombatEncounterSchema,
    CombatStatusEffectSchema,
    CombatTurnResponse,
    CreateEnemyRequest,
    EnemySchema,
)

logger = logging.getLogger(__name__)


def _derive_seed(base_seed: int, turn_number: int, actor: str) -> int:
    digest = hashlib.sha256(f"{base_seed}:{turn_number}:{actor}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _to_encounter_schema(
    enc: CombatEncounter,
    *,
    include_logs: bool = False,
    include_effects: bool = False,
) -> CombatEncounterSchema:
    logs = (
        [CombatActionLogSchema.model_validate(x) for x in (enc.action_logs or [])]
        if include_logs
        else []
    )
    effects = (
        [CombatStatusEffectSchema.model_validate(x) for x in (enc.status_effects or [])]
        if include_effects
        else []
    )
    return CombatEncounterSchema(
        id=enc.id,
        hunter_id=enc.hunter_id,
        enemy_id=enc.enemy_id,
        enemy_name=enc.enemy.name if enc.enemy else None,
        enemy_code=enc.enemy.code if enc.enemy else None,
        is_boss=bool(enc.enemy.is_boss) if enc.enemy else False,
        dungeon_raid_id=enc.dungeon_raid_id,
        status=enc.status,
        turn_number=enc.turn_number,
        player_hp=enc.player_hp,
        player_max_hp=enc.player_max_hp,
        player_mp=enc.player_mp,
        player_max_mp=enc.player_max_mp,
        enemy_hp=enc.enemy_hp,
        enemy_max_hp=enc.enemy_max_hp,
        player_defending=enc.player_defending,
        skill_cooldowns=dict(enc.skill_cooldowns or {}),
        reward_claimed=enc.reward_claimed,
        rewards_snapshot=enc.rewards_snapshot,
        player_stats_snapshot=enc.player_stats_snapshot,
        expires_at=enc.expires_at,
        started_at=enc.started_at,
        ended_at=enc.ended_at,
        action_logs=logs,
        active_effects=effects,
    )


def _active_effects_from_orm(enc: CombatEncounter) -> List[ActiveStatusEffect]:
    items: List[ActiveStatusEffect] = []
    for row in enc.status_effects or []:
        if row.remaining_turns <= 0:
            continue
        items.append(
            ActiveStatusEffect(
                id=row.id,
                effect_type=StatusEffectType(row.effect_type),
                category=StatusEffectCategory(row.category),
                source=StatusEffectSource(row.source),
                source_id=row.source_id,
                target=StatusEffectTarget(row.target),
                magnitude=float(row.magnitude),
                is_percentage=bool(row.is_percentage),
                remaining_turns=int(row.remaining_turns),
                max_duration=int(row.max_duration),
                stacks=int(row.stacks),
                max_stacks=int(row.max_stacks),
                stack_policy=StackPolicy(row.stack_policy),
                shield_remaining=int(row.shield_remaining),
                applied_turn=int(row.applied_turn),
                last_tick_turn=row.last_tick_turn,
            )
        )
    return items


def _enemy_resistances(enemy: EnemyDefinition) -> Tuple[Set[str], Dict[str, float]]:
    raw = enemy.status_resistances or {}
    imm = {str(x).upper() for x in raw.get("immunities", [])} if isinstance(raw, dict) else set()
    res_raw = raw.get("resistances", {}) if isinstance(raw, dict) else {}
    res = (
        {str(k).upper(): float(v) for k, v in res_raw.items()}
        if isinstance(res_raw, dict)
        else {}
    )
    return imm, res


class CombatService:
    """Orchestrates server-authoritative enemies, encounters, skills, rewards, and events."""

    def __init__(
        self,
        combat_repo: CombatRepository | None = None,
        combat_engine: CombatEngine | None = None,
        stat_engine: StatCalculationEngine | None = None,
        skill_repo: SkillRepository | None = None,
        skill_engine: SkillEngine | None = None,
        equipment_repo: EquipmentRepository | None = None,
        equipment_engine: EquipmentEngine | None = None,
        status_effect_engine: StatusEffectEngine | None = None,
    ) -> None:
        self.combat_repo = combat_repo or CombatRepository()
        self.combat_engine = combat_engine or CombatEngine()
        self.stat_engine = stat_engine or StatCalculationEngine()
        self.skill_repo = skill_repo or SQLAlchemySkillRepository()
        self.skill_engine = skill_engine or SkillEngine()
        self.equipment_repo = equipment_repo or SQLAlchemyEquipmentRepository()
        self.equipment_engine = equipment_engine or EquipmentEngine()
        self.status_effect_engine = status_effect_engine or StatusEffectEngine()

    def _load_active_equipment_with_slots(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Tuple[List[InventoryItem], Dict[uuid.UUID, EquipmentSlot], Optional[str], bool]:
        """Load active equipped gear with affixes eagerly loaded (default loadout first)."""
        default_loadout = self.equipment_repo.get_user_default_loadout(uow, user_id)
        if default_loadout is not None:
            eq_rows = (
                uow.db.execute(
                    select(Equipment).where(
                        Equipment.user_id == user_id,
                        Equipment.loadout_id == default_loadout.id,
                    )
                )
                .scalars()
                .all()
            )
            slot_map: Dict[uuid.UUID, EquipmentSlot] = {}
            item_ids: List[uuid.UUID] = []
            for eq in eq_rows:
                if eq.inventory_item_id is not None:
                    slot_map[eq.inventory_item_id] = eq.slot
                    item_ids.append(eq.inventory_item_id)
            if item_ids:
                items = list(
                    uow.db.execute(
                        select(InventoryItem)
                        .options(selectinload(InventoryItem.affixes))
                        .where(
                            InventoryItem.id.in_(item_ids),
                            InventoryItem.deleted_at.is_(None),
                        )
                    )
                    .scalars()
                    .all()
                )
                return items, slot_map, str(default_loadout.id), True

        items = list(
            uow.db.execute(
                select(InventoryItem)
                .options(selectinload(InventoryItem.affixes))
                .where(
                    InventoryItem.user_id == user_id,
                    InventoryItem.is_equipped.is_(True),
                    InventoryItem.deleted_at.is_(None),
                )
            )
            .scalars()
            .all()
        )
        return items, {}, None, False

    def _resolve_player_combat_profile(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Tuple[CombatParticipant, int, int, Dict[str, Any]]:
        """Compute authoritative equipment-aware combat stats and immutable snapshot payload."""
        user = uow.db.get(User, user_id)
        profile = uow.db.get(Profile, user_id)
        attrs_rows = (
            uow.db.execute(
                select(HunterAttributeModel).where(HunterAttributeModel.user_id == user_id)
            )
            .scalars()
            .all()
        )
        attrs: Dict[AttributeType, int] = {}
        buff_bonuses: Dict[str, int] = {}
        for row in attrs_rows:
            # Exclude row.equipment_bonus because live equipped gear is aggregated below.
            attrs[row.attribute_type] = int(row.base_value) + int(row.bonus_value or 0)
            if row.buff_bonus:
                key = row.attribute_type.value.lower()
                buff_bonuses[key] = buff_bonuses.get(key, 0) + int(row.buff_bonus)
        if not attrs and profile is not None:
            lvl_bonus = max(0, profile.level - 1)
            attrs = {
                AttributeType.STRENGTH: 10 + lvl_bonus,
                AttributeType.AGILITY: 10 + lvl_bonus,
                AttributeType.VITALITY: 10 + lvl_bonus,
                AttributeType.INTELLIGENCE: 10 + lvl_bonus,
                AttributeType.PERCEPTION: 10 + lvl_bonus,
                AttributeType.LUCK: 10,
            }

        equipped_items, slot_map, loadout_id, trust_list = (
            self._load_active_equipment_with_slots(uow, user_id)
        )
        eq_bonuses, eq_meta = self.equipment_engine.calculate_effective_combat_bonuses(
            equipped_items,
            owner_id=user_id,
            slot_by_item_id=slot_map,
            trust_equipped_list=trust_list,
        )

        res = self.stat_engine.calculate_stats(
            attributes=attrs,
            equipment_bonuses=eq_bonuses,
            buff_bonuses=buff_bonuses,
        )
        stats = res.data
        assert stats is not None
        player_name = user.username if user else "Hunter"
        participant = CombatParticipant(
            name=player_name,
            attack_power=stats.attack_power,
            magic_power=stats.magic_power,
            defense=stats.defense,
            magic_defense=stats.magic_defense,
            accuracy=stats.accuracy,
            evasion=stats.evasion,
            critical_chance=stats.critical_chance,
            critical_damage=stats.critical_damage,
        )
        snapshot: Dict[str, Any] = {
            "snapshot_version": 1,
            "name": player_name,
            "attack_power": stats.attack_power,
            "magic_power": stats.magic_power,
            "defense": stats.defense,
            "magic_defense": stats.magic_defense,
            "max_hp": stats.max_hp,
            "max_mp": stats.max_mp,
            "accuracy": stats.accuracy,
            "evasion": stats.evasion,
            "critical_chance": stats.critical_chance,
            "critical_damage": stats.critical_damage,
            "attack_speed": stats.attack_speed,
            "power_score": stats.power_score,
            "attribute_totals": dict(stats.attribute_totals),
            "equipment_bonuses": dict(eq_bonuses),
            "buff_bonuses": dict(buff_bonuses),
            "equipped_item_ids": eq_meta["equipped_item_ids"],
            "broken_item_ids": eq_meta["broken_item_ids"],
            "skipped_item_ids": eq_meta["skipped_item_ids"],
            "loadout_id": loadout_id,
        }
        return participant, stats.max_hp, stats.max_mp, snapshot

    @staticmethod
    def _participant_from_snapshot(snapshot: Dict[str, Any]) -> CombatParticipant:
        return CombatParticipant(
            name=str(snapshot.get("name", "Hunter")),
            attack_power=int(snapshot["attack_power"]),
            magic_power=int(snapshot["magic_power"]),
            defense=int(snapshot["defense"]),
            magic_defense=int(snapshot["magic_defense"]),
            accuracy=float(snapshot["accuracy"]),
            evasion=float(snapshot["evasion"]),
            critical_chance=float(snapshot["critical_chance"]),
            critical_damage=float(snapshot["critical_damage"]),
        )

    def _compute_player_participant(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Tuple[CombatParticipant, int, int]:
        participant, max_hp, max_mp, _ = self._resolve_player_combat_profile(uow, user_id)
        return participant, max_hp, max_mp

    @staticmethod
    def _enemy_participant(enemy: EnemyDefinition) -> CombatParticipant:
        return CombatParticipant(
            name=enemy.name,
            attack_power=enemy.attack_power,
            magic_power=enemy.magic_power,
            defense=enemy.defense,
            magic_defense=enemy.magic_defense,
            accuracy=enemy.accuracy,
            evasion=enemy.evasion,
            critical_chance=enemy.critical_chance,
            critical_damage=enemy.critical_damage,
        )

    # ---- Enemies ----

    def create_enemy(
        self, uow: AbstractUnitOfWork, body: CreateEnemyRequest
    ) -> EnemySchema:
        with uow:
            if self.combat_repo.get_enemy_by_code(uow.db, body.code) is not None:
                raise ConflictException(
                    f"Enemy with code '{body.code}' already exists.",
                    code="ENEMY_CODE_EXISTS",
                )
            drops = [d.model_dump() for d in body.drop_table] if body.drop_table else None
            validated_effects: Optional[List[Dict[str, Any]]] = None
            if body.status_effects is not None:
                validated_effects = []
                for entry in body.status_effects:
                    raw = entry.model_dump()
                    spec = self.status_effect_engine.parse_spec_dict(
                        raw,
                        default_source=StatusEffectSource.ENEMY,
                        default_target=StatusEffectTarget.PLAYER,
                    )
                    if spec is None:
                        raise ValidationException(
                            f"Invalid enemy status effect: {entry.effect_type}",
                            code="INVALID_STATUS_EFFECT",
                        )
                    ok, err = self.status_effect_engine.validate_spec(spec)
                    if not ok:
                        raise ValidationException(
                            err or "Invalid status effect configuration.",
                            code="INVALID_STATUS_EFFECT",
                        )
                    validated_effects.append(raw)
            resistances = (
                body.status_resistances.model_dump()
                if body.status_resistances is not None
                else None
            )
            enemy = EnemyDefinition(
                code=body.code.strip().lower(),
                name=body.name.strip(),
                description=body.description.strip() if body.description else None,
                enemy_type=body.enemy_type,
                level=body.level,
                difficulty_rating=body.difficulty_rating,
                max_hp=body.max_hp,
                attack_power=body.attack_power,
                magic_power=body.magic_power,
                defense=body.defense,
                magic_defense=body.magic_defense,
                accuracy=body.accuracy,
                evasion=body.evasion,
                critical_chance=body.critical_chance,
                critical_damage=body.critical_damage,
                xp_reward=body.xp_reward,
                gold_reward=body.gold_reward,
                drop_table=drops,
                status_effects=validated_effects,
                status_resistances=resistances,
                is_boss=body.is_boss
                or body.enemy_type in (EnemyType.BOSS, EnemyType.WORLD_BOSS),
                is_active=True,
            )
            uow.db.add(enemy)
            try:
                uow.flush()
            except IntegrityError:
                raise ConflictException(
                    "Enemy code already exists.", code="ENEMY_CODE_EXISTS"
                )
            return EnemySchema.model_validate(enemy)

    def get_enemy(self, uow: AbstractUnitOfWork, enemy_id: uuid.UUID) -> EnemySchema:
        with uow:
            enemy = self.combat_repo.get_enemy_by_id(uow.db, enemy_id)
            if enemy is None or not enemy.is_active:
                raise NotFoundException("Enemy not found.", code="ENEMY_NOT_FOUND")
            return EnemySchema.model_validate(enemy)

    def list_enemies(
        self,
        uow: AbstractUnitOfWork,
        *,
        is_boss: Optional[bool] = None,
        enemy_type: Optional[EnemyType] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[EnemySchema], int]:
        with uow:
            rows, total = self.combat_repo.list_enemies(
                uow.db,
                is_boss=is_boss,
                enemy_type=enemy_type,
                offset=offset,
                limit=limit,
            )
            return ([EnemySchema.model_validate(r) for r in rows], total)

    # ---- Encounters ----

    def start_encounter(
        self,
        uow: AbstractUnitOfWork,
        hunter_id: uuid.UUID,
        enemy_id: uuid.UUID,
        *,
        dungeon_raid_id: Optional[uuid.UUID] = None,
        duration_minutes: int = 30,
        rng_seed: Optional[int] = None,
    ) -> CombatEncounterSchema:
        now = datetime.now(timezone.utc)
        with uow:
            enemy = self.combat_repo.get_enemy_by_id(uow.db, enemy_id)
            if enemy is None or not enemy.is_active:
                raise NotFoundException("Enemy not found.", code="ENEMY_NOT_FOUND")

            if dungeon_raid_id is not None:
                raid = uow.db.get(DungeonRaid, dungeon_raid_id)
                if raid is None or raid.hunter_id != hunter_id:
                    raise NotFoundException(
                        "Dungeon raid not found.", code="RAID_NOT_FOUND"
                    )
                if raid.status != DungeonRaidStatus.ACTIVE:
                    raise ConflictException(
                        "Dungeon raid is not active.", code="RAID_NOT_ACTIVE"
                    )

            _, max_hp, max_mp, stats_snapshot = self._resolve_player_combat_profile(
                uow, hunter_id
            )
            seed = (
                int(rng_seed)
                if rng_seed is not None
                else int.from_bytes(uuid.uuid4().bytes[:4], "big") % (2**31)
            )
            enc = CombatEncounter(
                hunter_id=hunter_id,
                enemy_id=enemy.id,
                dungeon_raid_id=dungeon_raid_id,
                status=EncounterStatus.ACTIVE,
                turn_number=0,
                player_hp=max_hp,
                player_max_hp=max_hp,
                player_mp=max_mp,
                player_max_mp=max_mp,
                enemy_hp=enemy.max_hp,
                enemy_max_hp=enemy.max_hp,
                player_defending=False,
                skill_cooldowns={},
                player_stats_snapshot=stats_snapshot,
                rng_seed=seed,
                expires_at=now + timedelta(minutes=max(1, duration_minutes)),
                started_at=now,
            )
            uow.db.add(enc)
            uow.flush()
            uow.db.refresh(enc, ["enemy", "action_logs", "status_effects"])
            return _to_encounter_schema(enc, include_logs=True, include_effects=True)

    def get_encounter(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, encounter_id: uuid.UUID
    ) -> CombatEncounterSchema:
        with uow:
            enc = self.combat_repo.get_encounter(uow.db, encounter_id)
            if enc is None or enc.hunter_id != hunter_id:
                raise NotFoundException(
                    "Combat encounter not found.", code="ENCOUNTER_NOT_FOUND"
                )
            return _to_encounter_schema(enc, include_logs=True, include_effects=True)

    def list_encounters(
        self,
        uow: AbstractUnitOfWork,
        hunter_id: uuid.UUID,
        *,
        status: Optional[EncounterStatus] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[CombatEncounterSchema], int]:
        with uow:
            rows, total = self.combat_repo.list_encounters(
                uow.db, hunter_id, status=status, offset=offset, limit=limit
            )
            return (
                [
                    _to_encounter_schema(r, include_logs=False, include_effects=False)
                    for r in rows
                ],
                total,
            )

    def cancel_encounter(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, encounter_id: uuid.UUID
    ) -> CombatEncounterSchema:
        now = datetime.now(timezone.utc)
        with uow:
            enc = self.combat_repo.get_encounter(uow.db, encounter_id, for_update=True)
            if enc is None or enc.hunter_id != hunter_id:
                raise NotFoundException(
                    "Combat encounter not found.", code="ENCOUNTER_NOT_FOUND"
                )
            if enc.status != EncounterStatus.ACTIVE:
                raise ConflictException(
                    f"Encounter is already {enc.status.value}.",
                    code="ENCOUNTER_NOT_ACTIVE",
                )
            res = uow.db.execute(
                update(CombatEncounter)
                .where(
                    CombatEncounter.id == encounter_id,
                    CombatEncounter.status == EncounterStatus.ACTIVE,
                )
                .values(status=EncounterStatus.CANCELLED, ended_at=now, updated_at=now)
            )
            if int(res.rowcount or 0) != 1:  # type: ignore[attr-defined]
                raise ConflictException(
                    "Encounter could not be cancelled.", code="ENCOUNTER_NOT_ACTIVE"
                )
            uow.db.refresh(enc, ["enemy", "action_logs", "status_effects"])
            return _to_encounter_schema(enc, include_logs=True, include_effects=True)

    # ---- Turn Resolution & Rewards ----

    def _grant_victory_rewards_atomic(
        self,
        uow: AbstractUnitOfWork,
        enc: CombatEncounter,
        enemy: EnemyDefinition,
        now: datetime,
    ) -> Tuple[Dict[str, Any], List[DomainEvent]]:
        """Atomically record CombatRewardClaim and grant gold/XP/drops via RewardEngine."""
        existing = self.combat_repo.get_reward_claim(uow.db, enc.id)
        if existing is not None:
            return existing.rewards_snapshot or {}, []

        commands: List[RewardCommand] = []
        if enemy.xp_reward > 0:
            commands.append(RewardCommand(reward_type=RewardType.XP, value=enemy.xp_reward))
        if enemy.gold_reward > 0:
            commands.append(
                RewardCommand(reward_type=RewardType.GOLD, value=enemy.gold_reward)
            )

        drop_rng = random.Random(_derive_seed(enc.rng_seed, enc.turn_number, "drops"))
        items_dropped: List[Dict[str, Any]] = []
        for entry in enemy.drop_table or []:
            chance = float(entry.get("chance", 1.0))
            if drop_rng.random() <= chance:
                qty = max(1, int(entry.get("quantity", 1)))
                meta = {
                    "item_name": str(entry.get("item_name", "Monster Drop")),
                    "item_type": str(entry.get("item_type", "consumable")),
                    "rarity": str(entry.get("rarity", "Common")),
                }
                items_dropped.append({**meta, "quantity": qty})
                commands.append(
                    RewardCommand(reward_type=RewardType.ITEM, value=qty, metadata=meta)
                )

        snapshot: Dict[str, Any] = {
            "xp_earned": enemy.xp_reward,
            "gold_earned": enemy.gold_reward,
            "items_dropped": items_dropped,
        }
        claim = CombatRewardClaim(
            encounter_id=enc.id,
            hunter_id=enc.hunter_id,
            enemy_id=enemy.id,
            xp_earned=enemy.xp_reward,
            gold_earned=enemy.gold_reward,
            rewards_snapshot=snapshot,
            claimed_at=now,
        )
        try:
            with uow.db.begin_nested():
                uow.db.add(claim)
                uow.flush()
        except IntegrityError:
            return snapshot, []

        events: List[DomainEvent] = []
        if commands:
            source = RewardSource.DUNGEON if enc.dungeon_raid_id else RewardSource.EVENT
            reward_res = RewardEngine().grant_rewards(
                db=uow.db,
                user_id=enc.hunter_id,
                commands=commands,
                source=source,
                quest_id=None,
                hunter_quest_id=enc.id,
                manage_transaction=False,
            )
            events.extend(reward_res.events)
        return snapshot, events

    def _apply_status_specs(
        self,
        uow: AbstractUnitOfWork,
        enc: CombatEncounter,
        active_fx: List[ActiveStatusEffect],
        specs: List[StatusEffectSpec],
        *,
        turn_number: int,
        seed_tag: str,
        enemy_immunities: Set[str],
        enemy_resistances: Dict[str, float],
    ) -> List[ActiveStatusEffect]:
        for idx, spec in enumerate(specs):
            imm = enemy_immunities if spec.target == StatusEffectTarget.ENEMY else None
            res = enemy_resistances if spec.target == StatusEffectTarget.ENEMY else None
            active_fx, app_res = self.status_effect_engine.apply_effect(
                active_fx,
                spec,
                current_turn=turn_number,
                immunities=imm,
                resistances=res,
                rng_seed=_derive_seed(enc.rng_seed, turn_number, f"{seed_tag}:{idx}"),
            )
            if app_res.outcome == "resisted":
                uow.collect_event(
                    DomainEvent(
                        event_type=EventType.COMBAT_STATUS_RESISTED,
                        user_id=enc.hunter_id,
                        source="CombatService",
                        data={
                            "encounter_id": str(enc.id),
                            "effect_type": spec.effect_type.value,
                            "target": spec.target.value,
                            "turn": turn_number,
                            "reason": app_res.reason,
                        },
                    )
                )
            elif app_res.outcome in ("applied", "refreshed", "stacked", "replaced") and app_res.effect is not None:
                uow.collect_event(
                    DomainEvent(
                        event_type=EventType.COMBAT_STATUS_APPLIED,
                        user_id=enc.hunter_id,
                        source="CombatService",
                        data={
                            "encounter_id": str(enc.id),
                            "effect_id": str(app_res.effect.id),
                            "effect_type": app_res.effect.effect_type.value,
                            "target": app_res.effect.target.value,
                            "outcome": app_res.outcome,
                            "stacks": app_res.effect.stacks,
                            "remaining_turns": app_res.effect.remaining_turns,
                            "source": app_res.effect.source.value,
                            "turn": turn_number,
                        },
                    )
                )
        return active_fx

    def _emit_tick_events(
        self,
        uow: AbstractUnitOfWork,
        enc: CombatEncounter,
        triggers: list,
        *,
        turn_number: int,
    ) -> None:
        for trig in triggers:
            if trig.kind in ("dot", "hot"):
                uow.collect_event(
                    DomainEvent(
                        event_type=EventType.COMBAT_STATUS_TRIGGERED,
                        user_id=enc.hunter_id,
                        source="CombatService",
                        data={
                            "encounter_id": str(enc.id),
                            "effect_id": str(trig.effect_id),
                            "effect_type": trig.effect_type.value,
                            "target": trig.target.value,
                            "kind": trig.kind,
                            "amount": trig.amount,
                            "stacks": trig.stacks,
                            "turn": turn_number,
                        },
                    )
                )

    def _emit_expired_events(
        self,
        uow: AbstractUnitOfWork,
        enc: CombatEncounter,
        expired: List[ActiveStatusEffect],
        *,
        turn_number: int,
    ) -> None:
        for fx in expired:
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.COMBAT_STATUS_EXPIRED,
                    user_id=enc.hunter_id,
                    source="CombatService",
                    data={
                        "encounter_id": str(enc.id),
                        "effect_id": str(fx.id),
                        "effect_type": fx.effect_type.value,
                        "target": fx.target.value,
                        "turn": turn_number,
                    },
                )
            )

    def _finalize_victory(
        self,
        uow: AbstractUnitOfWork,
        enc: CombatEncounter,
        enemy: EnemyDefinition,
        now: datetime,
        new_turn: int,
    ) -> None:
        enc.status = EncounterStatus.VICTORY
        enc.ended_at = now
        enc.reward_claimed = True
        snapshot, reward_events = self._grant_victory_rewards_atomic(uow, enc, enemy, now)
        enc.rewards_snapshot = snapshot
        uow.collect_events(reward_events)
        uow.collect_event(
            DomainEvent(
                event_type=EventType.ENEMY_DEFEATED,
                user_id=enc.hunter_id,
                source="CombatService",
                data={
                    "encounter_id": str(enc.id),
                    "enemy_id": str(enemy.id),
                    "enemy_code": enemy.code,
                    "enemy_name": enemy.name,
                    "is_boss": enemy.is_boss,
                    "event_id": f"combat:{enc.id}:enemy_defeated",
                },
            )
        )
        if enemy.is_boss:
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.BOSS_DEFEATED,
                    user_id=enc.hunter_id,
                    source="CombatService",
                    data={
                        "encounter_id": str(enc.id),
                        "enemy_id": str(enemy.id),
                        "boss_name": enemy.name,
                        "enemy_code": enemy.code,
                        "event_id": f"combat:{enc.id}:boss_defeated",
                    },
                )
            )
        uow.collect_event(
            DomainEvent(
                event_type=EventType.COMBAT_VICTORY,
                user_id=enc.hunter_id,
                source="CombatService",
                data={
                    "encounter_id": str(enc.id),
                    "enemy_code": enemy.code,
                    "turns": new_turn,
                    "rewards": snapshot,
                },
            )
        )

    def _finalize_defeat(
        self,
        uow: AbstractUnitOfWork,
        enc: CombatEncounter,
        enemy: EnemyDefinition,
        now: datetime,
        new_turn: int,
    ) -> None:
        enc.status = EncounterStatus.DEFEAT
        enc.ended_at = now
        uow.collect_event(
            DomainEvent(
                event_type=EventType.COMBAT_DEFEAT,
                user_id=enc.hunter_id,
                source="CombatService",
                data={
                    "encounter_id": str(enc.id),
                    "enemy_code": enemy.code,
                    "turns": new_turn,
                },
            )
        )

    def _commit_turn_response(
        self,
        uow: AbstractUnitOfWork,
        enc: CombatEncounter,
        active_fx: List[ActiveStatusEffect],
        actions_created: List[CombatActionLog],
    ) -> CombatTurnResponse:
        self.combat_repo.sync_status_effects(uow.db, enc, active_fx)
        uow.flush()
        uow.db.refresh(enc, ["enemy", "action_logs", "status_effects"])
        return CombatTurnResponse(
            encounter=_to_encounter_schema(
                enc, include_logs=True, include_effects=True
            ),
            actions_executed=[
                CombatActionLogSchema.model_validate(a) for a in actions_created
            ],
        )

    def submit_action(
        self,
        uow: AbstractUnitOfWork,
        hunter_id: uuid.UUID,
        encounter_id: uuid.UUID,
        action_type: CombatActionType,
        *,
        skill_id: Optional[uuid.UUID] = None,
        idempotency_key: Optional[str] = None,
    ) -> CombatTurnResponse:
        """Resolve one server-authoritative combat turn with status effects, idempotency, and CAS concurrency.

        Turn tick order (Sprint 8 Module 3):
        1. Lock encounter, verify ownership, replay idempotency key if already processed.
        2. Validate ACTIVE status, expiration, and optimistic turn CAS (turn_number + 1).
        3. Player start-of-turn: tick DOT/HOT effects (max once/turn); check DEFEAT.
        4. Check player CC: SILENCE rejects SKILL; STUN/FREEZE skips player action.
        5. Recompute modified stats (base snapshot -> flat -> percentage -> clamp).
        6. Resolve player action, damage reduction, shield absorption, and skill status specs.
        7. Decrement/expire player effects with applied_turn < new_turn.
        8. Check enemy HP -> VICTORY if <= 0.
        9. Enemy start-of-turn: tick DOT/HOT effects; check VICTORY.
        10. Enemy action (skipped if STUN/FREEZE), defend/reduction/shield mitigation, enemy status specs.
        11. Decrement/expire enemy effects with applied_turn < new_turn.
        12. Check player HP -> DEFEAT if <= 0.
        13. Reconcile combat_status_effects, logs, events, and encounter atomically.
        """
        now = datetime.now(timezone.utc)
        expired_hit = False

        with uow:
            enc = self.combat_repo.get_encounter(uow.db, encounter_id, for_update=True)
            if enc is None:
                raise NotFoundException(
                    "Combat encounter not found.", code="ENCOUNTER_NOT_FOUND"
                )
            if enc.hunter_id != hunter_id:
                raise ForbiddenException(
                    "You do not own this combat encounter.",
                    code="ENCOUNTER_FORBIDDEN",
                )

            # Replay protection before checking status so retrying a winning action stays idempotent
            if idempotency_key:
                prev_log = self.combat_repo.get_action_by_idempotency(
                    uow.db, encounter_id, idempotency_key
                )
                if prev_log is not None:
                    return CombatTurnResponse(
                        encounter=_to_encounter_schema(
                            enc, include_logs=True, include_effects=True
                        ),
                        actions_executed=[CombatActionLogSchema.model_validate(prev_log)],
                        replayed=True,
                    )

            if enc.status != EncounterStatus.ACTIVE:
                raise ConflictException(
                    f"Encounter is already {enc.status.value}.",
                    code="ENCOUNTER_NOT_ACTIVE",
                )

            expires_at = _ensure_utc(enc.expires_at)
            if expires_at is not None and now > expires_at:
                uow.db.execute(
                    update(CombatEncounter)
                    .where(
                        CombatEncounter.id == encounter_id,
                        CombatEncounter.status == EncounterStatus.ACTIVE,
                    )
                    .values(status=EncounterStatus.EXPIRED, ended_at=now, updated_at=now)
                )
                uow.commit()
                expired_hit = True
            else:
                expected_turn = enc.turn_number
                new_turn = expected_turn + 1
                cas = uow.db.execute(
                    update(CombatEncounter)
                    .where(
                        CombatEncounter.id == encounter_id,
                        CombatEncounter.status == EncounterStatus.ACTIVE,
                        CombatEncounter.turn_number == expected_turn,
                    )
                    .values(turn_number=new_turn, updated_at=now)
                )
                if int(cas.rowcount or 0) != 1:  # type: ignore[attr-defined]
                    raise ConflictException(
                        "Concurrent combat action detected; retry with latest state.",
                        code="CONCURRENT_COMBAT_ACTION",
                    )
                enc.turn_number = new_turn

                enemy = enc.enemy
                enemy_imm, enemy_res = _enemy_resistances(enemy)
                base_player_p = (
                    self._participant_from_snapshot(enc.player_stats_snapshot)
                    if enc.player_stats_snapshot
                    else self._compute_player_participant(uow, hunter_id)[0]
                )
                base_enemy_p = self._enemy_participant(enemy)
                active_fx = _active_effects_from_orm(enc)

                actions_created: List[CombatActionLog] = []
                cooldowns = dict(enc.skill_cooldowns or {})
                is_defending = False

                # --- Step 3: Player start-of-turn DOT/HOT & CC check ---
                p_tick = self.status_effect_engine.process_start_of_turn(
                    active_fx,
                    target=StatusEffectTarget.PLAYER,
                    current_hp=enc.player_hp,
                    max_hp=enc.player_max_hp,
                    current_turn=new_turn,
                )
                enc.player_hp = p_tick.new_hp
                self._emit_tick_events(uow, enc, p_tick.triggers, turn_number=new_turn)
                if p_tick.dot_damage > 0 or p_tick.hot_healing > 0:
                    parts: List[str] = []
                    if p_tick.dot_damage > 0:
                        parts.append(f"took {p_tick.dot_damage} periodic damage")
                    if p_tick.hot_healing > 0:
                        parts.append(f"healed {p_tick.hot_healing} HP")
                    tick_log = CombatActionLog(
                        encounter_id=enc.id,
                        turn_number=new_turn,
                        actor="player",
                        action_type="STATUS_TICK",
                        is_hit=True,
                        is_evaded=False,
                        is_critical=False,
                        damage_dealt=p_tick.dot_damage,
                        mp_spent=0,
                        target_hp_after=enc.player_hp,
                        summary=f"{base_player_p.name} " + " and ".join(parts) + ".",
                    )
                    uow.db.add(tick_log)
                    actions_created.append(tick_log)

                if enc.player_hp <= 0:
                    self._finalize_defeat(uow, enc, enemy, now, new_turn)
                    return self._commit_turn_response(
                        uow, enc, active_fx, actions_created
                    )

                # --- Step 4: Player CC restriction checks ---
                if not p_tick.is_action_blocked and p_tick.is_skill_blocked and action_type == CombatActionType.SKILL:
                    raise ValidationException(
                        "You are silenced and cannot use skills.",
                        code="PLAYER_SILENCED",
                    )

                # --- Step 5: Compute effective stats for player action ---
                p_eff = self.status_effect_engine.compute_modified_participant(
                    base_player_p, active_fx, target=StatusEffectTarget.PLAYER
                )
                e_eff = self.status_effect_engine.compute_modified_participant(
                    base_enemy_p, active_fx, target=StatusEffectTarget.ENEMY
                )

                # --- Step 6: Player action ---
                if p_tick.is_action_blocked:
                    cc_log = CombatActionLog(
                        encounter_id=enc.id,
                        turn_number=new_turn,
                        actor="player",
                        action_type="STATUS_SKIPPED",
                        idempotency_key=idempotency_key,
                        is_hit=False,
                        is_evaded=False,
                        is_critical=False,
                        damage_dealt=0,
                        mp_spent=0,
                        target_hp_after=enc.enemy_hp,
                        summary=f"{base_player_p.name} is incapacitated and loses the turn.",
                    )
                    uow.db.add(cc_log)
                    actions_created.append(cc_log)
                elif action_type == CombatActionType.FLEE:
                    enc.status = EncounterStatus.CANCELLED
                    enc.ended_at = now
                    log = CombatActionLog(
                        encounter_id=enc.id,
                        turn_number=new_turn,
                        actor="player",
                        action_type=action_type.value,
                        idempotency_key=idempotency_key,
                        is_hit=True,
                        is_evaded=False,
                        is_critical=False,
                        damage_dealt=0,
                        mp_spent=0,
                        target_hp_after=enc.enemy_hp,
                        summary=f"{p_eff.participant.name} fled from {enemy.name}.",
                    )
                    uow.db.add(log)
                    actions_created.append(log)
                    return self._commit_turn_response(
                        uow, enc, active_fx, actions_created
                    )
                elif action_type == CombatActionType.DEFEND:
                    is_defending = True
                    p_log = CombatActionLog(
                        encounter_id=enc.id,
                        turn_number=new_turn,
                        actor="player",
                        action_type=action_type.value,
                        idempotency_key=idempotency_key,
                        is_hit=True,
                        is_evaded=False,
                        is_critical=False,
                        damage_dealt=0,
                        mp_spent=0,
                        target_hp_after=enc.enemy_hp,
                        summary=f"{p_eff.participant.name} took a defensive stance.",
                    )
                    uow.db.add(p_log)
                    actions_created.append(p_log)
                elif action_type == CombatActionType.SKILL:
                    if skill_id is None:
                        raise ValidationException(
                            "skill_id is required for SKILL action.",
                            code="SKILL_ID_REQUIRED",
                        )
                    skill_tpl = self.skill_repo.get_skill_by_id(uow, skill_id)
                    if skill_tpl is None:
                        raise NotFoundException("Skill not found.", code="SKILL_NOT_FOUND")
                    hs = self.skill_repo.get_hunter_skill(uow, hunter_id, skill_id)
                    if hs is None:
                        raise ForbiddenException(
                            "Hunter has not unlocked this skill.",
                            code="SKILL_NOT_UNLOCKED",
                        )
                    ready_turn = int(cooldowns.get(str(skill_id), 0))
                    if new_turn < ready_turn:
                        raise ConflictException(
                            f"Skill is on cooldown until turn {ready_turn}.",
                            code="SKILL_ON_COOLDOWN",
                        )
                    exec_res = self.skill_engine.execute_skill(
                        hunter_skill=hs,
                        skill_template=skill_tpl,
                        current_mp=enc.player_mp,
                    )
                    if not exec_res.success or exec_res.data is None:
                        raise ValidationException(
                            exec_res.primary_error or "Skill execution failed.",
                            code="SKILL_EXECUTION_FAILED",
                        )
                    payload = exec_res.data
                    mp_spent = max(0, int(payload.mana_cost))
                    enc.player_mp = max(0, enc.player_mp - mp_spent)
                    cd_turns = (
                        max(1, math.ceil(skill_tpl.cooldown_seconds / 10))
                        if skill_tpl.cooldown_seconds > 0
                        else 0
                    )
                    if cd_turns > 0:
                        cooldowns[str(skill_id)] = new_turn + cd_turns

                    raw_dmg = int(payload.damage_multiplier * p_eff.participant.magic_power)
                    dmg = max(1, int(round(raw_dmg * (1.0 - e_eff.damage_reduction_pct)))) if raw_dmg > 0 else 0
                    active_fx, dmg, _absorbed = self.status_effect_engine.absorb_shield(
                        active_fx, target=StatusEffectTarget.ENEMY, incoming_damage=dmg
                    )
                    enc.enemy_hp = max(0, enc.enemy_hp - dmg)
                    p_log = CombatActionLog(
                        encounter_id=enc.id,
                        turn_number=new_turn,
                        actor="player",
                        action_type=action_type.value,
                        skill_id=skill_id,
                        idempotency_key=idempotency_key,
                        is_hit=True,
                        is_evaded=False,
                        is_critical=False,
                        damage_dealt=dmg,
                        mp_spent=mp_spent,
                        target_hp_after=enc.enemy_hp,
                        summary=f"{p_eff.participant.name} cast {skill_tpl.name} for {dmg} damage.",
                    )
                    uow.db.add(p_log)
                    actions_created.append(p_log)

                    # Apply authoritative status effects declared on Skill.scaling
                    skill_specs = self.status_effect_engine.specs_from_skill_scaling(
                        skill_tpl.scaling, source_id=str(skill_tpl.id)
                    )
                    if skill_specs:
                        active_fx = self._apply_status_specs(
                            uow,
                            enc,
                            active_fx,
                            skill_specs,
                            turn_number=new_turn,
                            seed_tag="player_fx",
                            enemy_immunities=enemy_imm,
                            enemy_resistances=enemy_res,
                        )
                else:
                    atk_type = (
                        "magical"
                        if action_type == CombatActionType.MAGIC_ATTACK
                        else "physical"
                    )
                    round_res = self.combat_engine.execute_combat_round(
                        attacker=p_eff.participant,
                        defender=e_eff.participant,
                        attack_type=atk_type,
                        target_hp=enc.enemy_hp,
                        rng_seed=_derive_seed(enc.rng_seed, new_turn, "player"),
                    )
                    assert round_res.data is not None
                    rr = round_res.data
                    dmg = rr.damage_dealt
                    if rr.is_hit and dmg > 0 and e_eff.damage_reduction_pct > 0.0:
                        dmg = max(1, int(round(dmg * (1.0 - e_eff.damage_reduction_pct))))
                    if rr.is_hit and dmg > 0:
                        active_fx, dmg, _absorbed = self.status_effect_engine.absorb_shield(
                            active_fx, target=StatusEffectTarget.ENEMY, incoming_damage=dmg
                        )
                    enc.enemy_hp = max(0, enc.enemy_hp - dmg) if rr.is_hit else enc.enemy_hp
                    summary = (
                        f"{p_eff.participant.name} dealt {dmg} damage to {enemy.name}"
                        + (" (CRIT!)." if rr.is_critical else ".")
                        if rr.is_hit
                        else f"{p_eff.participant.name}'s attack missed {enemy.name}."
                    )
                    p_log = CombatActionLog(
                        encounter_id=enc.id,
                        turn_number=new_turn,
                        actor="player",
                        action_type=action_type.value,
                        idempotency_key=idempotency_key,
                        is_hit=rr.is_hit,
                        is_evaded=rr.is_evaded,
                        is_critical=rr.is_critical,
                        damage_dealt=dmg,
                        mp_spent=0,
                        target_hp_after=enc.enemy_hp,
                        summary=summary,
                    )
                    uow.db.add(p_log)
                    actions_created.append(p_log)

                enc.player_defending = is_defending
                enc.skill_cooldowns = cooldowns

                # --- Step 7: Decrement/expire player effects from earlier turns ---
                active_fx, p_expired = self.status_effect_engine.decrement_and_expire(
                    active_fx, target=StatusEffectTarget.PLAYER, current_turn=new_turn
                )
                self._emit_expired_events(uow, enc, p_expired, turn_number=new_turn)

                # --- Step 8: Check victory from player action ---
                if enc.enemy_hp <= 0:
                    self._finalize_victory(uow, enc, enemy, now, new_turn)
                    return self._commit_turn_response(
                        uow, enc, active_fx, actions_created
                    )

                # --- Step 9: Enemy start-of-turn DOT/HOT & CC check ---
                e_tick = self.status_effect_engine.process_start_of_turn(
                    active_fx,
                    target=StatusEffectTarget.ENEMY,
                    current_hp=enc.enemy_hp,
                    max_hp=enc.enemy_max_hp,
                    current_turn=new_turn,
                )
                enc.enemy_hp = e_tick.new_hp
                self._emit_tick_events(uow, enc, e_tick.triggers, turn_number=new_turn)
                if e_tick.dot_damage > 0 or e_tick.hot_healing > 0:
                    e_parts: List[str] = []
                    if e_tick.dot_damage > 0:
                        e_parts.append(f"took {e_tick.dot_damage} periodic damage")
                    if e_tick.hot_healing > 0:
                        e_parts.append(f"healed {e_tick.hot_healing} HP")
                    e_tick_log = CombatActionLog(
                        encounter_id=enc.id,
                        turn_number=new_turn,
                        actor="enemy",
                        action_type="STATUS_TICK",
                        is_hit=True,
                        is_evaded=False,
                        is_critical=False,
                        damage_dealt=e_tick.dot_damage,
                        mp_spent=0,
                        target_hp_after=enc.enemy_hp,
                        summary=f"{enemy.name} " + " and ".join(e_parts) + ".",
                    )
                    uow.db.add(e_tick_log)
                    actions_created.append(e_tick_log)

                if enc.enemy_hp <= 0:
                    self._finalize_victory(uow, enc, enemy, now, new_turn)
                    return self._commit_turn_response(
                        uow, enc, active_fx, actions_created
                    )

                # --- Step 10: Enemy attack (unless stunned/frozen) ---
                if e_tick.is_action_blocked:
                    e_cc_log = CombatActionLog(
                        encounter_id=enc.id,
                        turn_number=new_turn,
                        actor="enemy",
                        action_type="STATUS_SKIPPED",
                        is_hit=False,
                        is_evaded=False,
                        is_critical=False,
                        damage_dealt=0,
                        mp_spent=0,
                        target_hp_after=enc.player_hp,
                        summary=f"{enemy.name} is incapacitated and skips the turn.",
                    )
                    uow.db.add(e_cc_log)
                    actions_created.append(e_cc_log)
                else:
                    # Recompute modified stats to reflect buffs/debuffs applied during player action
                    p_eff = self.status_effect_engine.compute_modified_participant(
                        base_player_p, active_fx, target=StatusEffectTarget.PLAYER
                    )
                    e_eff = self.status_effect_engine.compute_modified_participant(
                        base_enemy_p, active_fx, target=StatusEffectTarget.ENEMY
                    )
                    e_res = self.combat_engine.execute_combat_round(
                        attacker=e_eff.participant,
                        defender=p_eff.participant,
                        attack_type="physical",
                        target_hp=enc.player_hp,
                        rng_seed=_derive_seed(enc.rng_seed, new_turn, "enemy"),
                    )
                    assert e_res.data is not None
                    er = e_res.data
                    dmg = er.damage_dealt
                    if is_defending and dmg > 0:
                        dmg = max(1, int(dmg * 0.6))
                    if dmg > 0 and p_eff.damage_reduction_pct > 0.0:
                        dmg = max(1, int(round(dmg * (1.0 - p_eff.damage_reduction_pct))))
                    if dmg > 0:
                        active_fx, dmg, _absorbed = self.status_effect_engine.absorb_shield(
                            active_fx, target=StatusEffectTarget.PLAYER, incoming_damage=dmg
                        )
                    enc.player_hp = max(0, enc.player_hp - dmg)
                    e_summary = (
                        f"{enemy.name} dealt {dmg} damage to {p_eff.participant.name}."
                        if er.is_hit
                        else f"{enemy.name}'s attack missed {p_eff.participant.name}."
                    )
                    e_log = CombatActionLog(
                        encounter_id=enc.id,
                        turn_number=new_turn,
                        actor="enemy",
                        action_type="BASIC_ATTACK",
                        is_hit=er.is_hit,
                        is_evaded=er.is_evaded,
                        is_critical=er.is_critical,
                        damage_dealt=dmg,
                        mp_spent=0,
                        target_hp_after=enc.player_hp,
                        summary=e_summary,
                    )
                    uow.db.add(e_log)
                    actions_created.append(e_log)

                    if er.is_hit and enemy.status_effects:
                        enemy_specs = self.status_effect_engine.specs_from_enemy_definitions(
                            enemy.status_effects, source_id=str(enemy.id)
                        )
                        if enemy_specs:
                            active_fx = self._apply_status_specs(
                                uow,
                                enc,
                                active_fx,
                                enemy_specs,
                                turn_number=new_turn,
                                seed_tag="enemy_fx",
                                enemy_immunities=enemy_imm,
                                enemy_resistances=enemy_res,
                            )

                # --- Step 11: Decrement/expire enemy effects from earlier turns ---
                active_fx, e_expired = self.status_effect_engine.decrement_and_expire(
                    active_fx, target=StatusEffectTarget.ENEMY, current_turn=new_turn
                )
                self._emit_expired_events(uow, enc, e_expired, turn_number=new_turn)

                # --- Step 12: Check defeat ---
                if enc.player_hp <= 0:
                    self._finalize_defeat(uow, enc, enemy, now, new_turn)

                return self._commit_turn_response(
                    uow, enc, active_fx, actions_created
                )

        if expired_hit:
            raise ConflictException(
                "Combat encounter has expired.", code="ENCOUNTER_EXPIRED"
            )
        raise ConflictException("Combat action could not be resolved.", code="COMBAT_ERROR")
