from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker, Session

from app.core.config import settings

# Create engine with connections pool configurations
engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
)

# Local session factory
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


class Base(DeclarativeBase):
    """
    Common base mapping metadata class for all DB SQLAlchemy models.
    """
    pass


def verify_db_connection(db: Session) -> bool:
    """
    Executes SELECT 1 query to verify database connection viability.
    """
    try:
        db.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
