from fastapi import APIRouter
from app.api.endpoints import auth, dungeons, equipment, hunter, progression, quests, users

api_router = APIRouter()

api_router.include_router(auth.router, prefix="/auth", tags=["Authentication"])
api_router.include_router(users.router, prefix="/users", tags=["Users"])
api_router.include_router(quests.router, prefix="/quests", tags=["Quests"])
api_router.include_router(dungeons.router, prefix="/dungeons", tags=["Dungeons & Gates"])
api_router.include_router(hunter.router, prefix="/hunter", tags=["Hunter System"])
api_router.include_router(equipment.router, prefix="/equipment", tags=["Equipment & Inventory"])
api_router.include_router(progression.router, prefix="/progression", tags=["Hunter Progression"])


