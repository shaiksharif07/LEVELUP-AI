from fastapi import APIRouter

router = APIRouter()


@router.get("/")
async def list_dungeons():
    return {"message": "List available dungeons endpoint stub"}


@router.post("/{dungeon_id}/raid")
async def start_raid(dungeon_id: str):
    return {"message": f"Start raid for dungeon {dungeon_id} endpoint stub"}
