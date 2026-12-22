from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


def create_db_engine(database_url: str):
    """Create a SQLAlchemy engine with dialect-aware pooling configuration."""
    if database_url.startswith("sqlite"):
        return create_engine(
            database_url,
            connect_args={"check_same_thread": False},
        )
    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
    )


# Create dialect-aware engine
engine = create_db_engine(settings.DATABASE_URL)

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
