from fastapi import APIRouter

from app.api.endpoints import (
    activity,
    auth,
    combat,
    consumables,
    containers,
    dungeons,
    economy,
    equipment,
    guilds,
    hunter,
    inventory,
    items,
    loot,
    notifications,
    observability,
    progression,
    quests,
    social,
    trades,
    users,
)

api_router = APIRouter()

api_router.include_router(auth.router, prefix="/auth", tags=["Authentication"])
api_router.include_router(users.router, prefix="/users", tags=["Users"])
api_router.include_router(quests.router, prefix="/quests", tags=["Quests"])
api_router.include_router(dungeons.router, prefix="/dungeons", tags=["Dungeons & Gates"])
api_router.include_router(combat.router, prefix="/combat", tags=["Combat & Encounters"])
api_router.include_router(hunter.router, prefix="/hunter", tags=["Hunter System"])
api_router.include_router(items.router, prefix="/items", tags=["Items"])
# Register container and consumable sub-routers BEFORE /inventory/{item_id} to avoid path shadowing
api_router.include_router(containers.router, prefix="/inventory/containers", tags=["Containers"])
api_router.include_router(consumables.router, prefix="/inventory/consumables", tags=["Consumables"])
api_router.include_router(inventory.router, prefix="/inventory", tags=["Inventory"])
api_router.include_router(equipment.router, prefix="/equipment", tags=["Equipment"])
api_router.include_router(loot.router, prefix="/loot", tags=["Loot"])
api_router.include_router(trades.router, prefix="/trades", tags=["Trades"])
api_router.include_router(economy.router, prefix="/economy", tags=["Economy"])
api_router.include_router(social.players_router, prefix="/players", tags=["Player Discovery"])
api_router.include_router(social.friends_router, prefix="/friends", tags=["Friendships"])
api_router.include_router(social.blocks_router, prefix="/blocks", tags=["Blocking"])
api_router.include_router(guilds.router, prefix="/guilds", tags=["Guilds"])
api_router.include_router(notifications.router, prefix="/notifications", tags=["Notifications"])
api_router.include_router(activity.router, prefix="/activity", tags=["Activity Feed"])
api_router.include_router(observability.router, prefix="/observability", tags=["Observability"])
api_router.include_router(progression.router, prefix="/progression", tags=["Hunter Progression"])
