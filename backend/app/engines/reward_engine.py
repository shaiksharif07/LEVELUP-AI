import uuid
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.user import Profile, InventoryItem, ItemType


def award_gold(db: Session, user_id: uuid.UUID, amount: int) -> None:
    """
    Awards gold currency to the hunter's profile.
    """
    profile = db.get(Profile, user_id)
    if profile:
        profile.gold += amount
        db.add(profile)
        db.flush()


def award_item(
    db: Session,
    user_id: uuid.UUID,
    item_name: str,
    item_type: ItemType,
    rarity: str = "Common",
    power_bonus: int = 0,
    quantity: int = 1,
) -> InventoryItem:
    """
    Awards an item to the user's inventory.
    If the item is a TITLE or ARTIFACT and already owned, it updates it rather than duplicating it.
    """
    # Check if user already has this item
    stmt = select(InventoryItem).where(
        InventoryItem.user_id == user_id,
        InventoryItem.item_name == item_name,
        InventoryItem.item_type == item_type
    )
    existing_item = db.execute(stmt).scalar_one_or_none()

    if existing_item:
        if item_type in (ItemType.TITLE, ItemType.ARTIFACT):
            # Titles/Artifacts are unique, don't duplicate
            return existing_item
        existing_item.quantity += quantity
        db.add(existing_item)
        db.flush()
        return existing_item

    # Create new item
    new_item = InventoryItem(
        user_id=user_id,
        item_name=item_name,
        item_type=item_type,
        rarity=rarity,
        power_bonus=power_bonus,
        quantity=quantity,
        is_equipped=False,
        acquired_at=datetime.now(timezone.utc),
    )
    db.add(new_item)
    db.flush()
    return new_item
