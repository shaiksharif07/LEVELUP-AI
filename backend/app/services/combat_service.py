"""Server-authoritative Combat & Enemy Encounter service (Sprint 8 Modules 1–2)."""

import hashlib
import logging
import math
import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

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
    enc: CombatEncounter, *, include_logs: bool = False
) -> CombatEncounterSchema:
    logs = (
        [CombatActionLogSchema.model_validate(x) for x in (enc.action_logs or [])]
        if include_logs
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
    )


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
    ) -> None:
        self.combat_repo = combat_repo or CombatRepository()
        self.combat_engine = combat_engine or CombatEngine()
        self.stat_engine = stat_engine or StatCalculationEngine()
        self.skill_repo = skill_repo or SQLAlchemySkillRepository()
        self.skill_engine = skill_engine or SkillEngine()
        self.equipment_repo = equipment_repo or SQLAlchemyEquipmentRepository()
        self.equipment_engine = equipment_engine or EquipmentEngine()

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
            uow.db.refresh(enc, ["enemy", "action_logs"])
            return _to_encounter_schema(enc, include_logs=True)

    def get_encounter(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, encounter_id: uuid.UUID
    ) -> CombatEncounterSchema:
        with uow:
            enc = self.combat_repo.get_encounter(uow.db, encounter_id)
            if enc is None or enc.hunter_id != hunter_id:
                raise NotFoundException(
                    "Combat encounter not found.", code="ENCOUNTER_NOT_FOUND"
                )
            return _to_encounter_schema(enc, include_logs=True)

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
            return ([_to_encounter_schema(r, include_logs=False) for r in rows], total)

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
            uow.db.refresh(enc, ["enemy", "action_logs"])
            return _to_encounter_schema(enc, include_logs=True)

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
        """Resolve one server-authoritative combat turn with idempotency and CAS concurrency."""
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
                        encounter=_to_encounter_schema(enc, include_logs=True),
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
                # Optimistic turn CAS guarantees only one concurrent request executes turn N+1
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
                if enc.player_stats_snapshot:
                    player_p = self._participant_from_snapshot(enc.player_stats_snapshot)
                else:
                    player_p, _, _ = self._compute_player_participant(uow, hunter_id)
                enemy_p = self._enemy_participant(enemy)

                actions_created: List[CombatActionLog] = []
                cooldowns = dict(enc.skill_cooldowns or {})
                mp_spent = 0
                is_defending = False

                if action_type == CombatActionType.FLEE:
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
                        summary=f"{player_p.name} fled from {enemy.name}.",
                    )
                    uow.db.add(log)
                    actions_created.append(log)
                    uow.flush()
                    uow.db.refresh(enc, ["enemy", "action_logs"])
                    return CombatTurnResponse(
                        encounter=_to_encounter_schema(enc, include_logs=True),
                        actions_executed=[
                            CombatActionLogSchema.model_validate(a) for a in actions_created
                        ],
                    )

                if action_type == CombatActionType.DEFEND:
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
                        summary=f"{player_p.name} took a defensive stance.",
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

                    dmg = max(1, int(payload.damage_multiplier * player_p.magic_power))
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
                        summary=f"{player_p.name} cast {skill_tpl.name} for {dmg} damage.",
                    )
                    uow.db.add(p_log)
                    actions_created.append(p_log)
                else:
                    atk_type = (
                        "magical"
                        if action_type == CombatActionType.MAGIC_ATTACK
                        else "physical"
                    )
                    round_res = self.combat_engine.execute_combat_round(
                        attacker=player_p,
                        defender=enemy_p,
                        attack_type=atk_type,
                        target_hp=enc.enemy_hp,
                        rng_seed=_derive_seed(enc.rng_seed, new_turn, "player"),
                    )
                    assert round_res.data is not None
                    rr = round_res.data
                    enc.enemy_hp = rr.remaining_target_hp
                    summary = (
                        f"{player_p.name} dealt {rr.damage_dealt} damage to {enemy.name}"
                        + (" (CRIT!)." if rr.is_critical else ".")
                        if rr.is_hit
                        else f"{player_p.name}'s attack missed {enemy.name}."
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
                        damage_dealt=rr.damage_dealt,
                        mp_spent=0,
                        target_hp_after=enc.enemy_hp,
                        summary=summary,
                    )
                    uow.db.add(p_log)
                    actions_created.append(p_log)

                enc.player_defending = is_defending
                enc.skill_cooldowns = cooldowns

                # Victory resolution
                if enc.enemy_hp <= 0:
                    enc.status = EncounterStatus.VICTORY
                    enc.ended_at = now
                    enc.reward_claimed = True
                    snapshot, reward_events = self._grant_victory_rewards_atomic(
                        uow, enc, enemy, now
                    )
                    enc.rewards_snapshot = snapshot
                    uow.collect_events(reward_events)
                    uow.collect_event(
                        DomainEvent(
                            event_type=EventType.ENEMY_DEFEATED,
                            user_id=hunter_id,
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
                                user_id=hunter_id,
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
                            user_id=hunter_id,
                            source="CombatService",
                            data={
                                "encounter_id": str(enc.id),
                                "enemy_code": enemy.code,
                                "turns": new_turn,
                                "rewards": snapshot,
                            },
                        )
                    )
                else:
                    # Enemy counterattack turn
                    e_res = self.combat_engine.execute_combat_round(
                        attacker=enemy_p,
                        defender=player_p,
                        attack_type="physical",
                        target_hp=enc.player_hp,
                        rng_seed=_derive_seed(enc.rng_seed, new_turn, "enemy"),
                    )
                    assert e_res.data is not None
                    er = e_res.data
                    dmg = er.damage_dealt
                    if is_defending and dmg > 0:
                        dmg = max(1, int(dmg * 0.6))
                    enc.player_hp = max(0, enc.player_hp - dmg)
                    e_summary = (
                        f"{enemy.name} dealt {dmg} damage to {player_p.name}."
                        if er.is_hit
                        else f"{enemy.name}'s attack missed {player_p.name}."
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

                    if enc.player_hp <= 0:
                        enc.status = EncounterStatus.DEFEAT
                        enc.ended_at = now
                        uow.collect_event(
                            DomainEvent(
                                event_type=EventType.COMBAT_DEFEAT,
                                user_id=hunter_id,
                                source="CombatService",
                                data={
                                    "encounter_id": str(enc.id),
                                    "enemy_code": enemy.code,
                                    "turns": new_turn,
                                },
                            )
                        )

                uow.flush()
                uow.db.refresh(enc, ["enemy", "action_logs"])
                return CombatTurnResponse(
                    encounter=_to_encounter_schema(enc, include_logs=True),
                    actions_executed=[
                        CombatActionLogSchema.model_validate(a) for a in actions_created
                    ],
                )

        if expired_hit:
            raise ConflictException(
                "Combat encounter has expired.", code="ENCOUNTER_EXPIRED"
            )
        raise ConflictException("Combat action could not be resolved.", code="COMBAT_ERROR")
