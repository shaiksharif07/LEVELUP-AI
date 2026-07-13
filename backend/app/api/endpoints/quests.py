from fastapi import APIRouter

router = APIRouter()


@router.get("/daily")
async def get_daily_quests():
    return {"message": "Get active quests endpoint stub"}


@router.post("/{quest_id}/complete")
async def complete_quest(quest_id: str):
    return {"message": f"Complete quest {quest_id} endpoint stub"}
