from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


def normalize_database_url(database_url: str) -> str:
    """
    Ensure bare PostgreSQL URLs explicitly select the installed psycopg2 driver.

    Prevents SQLAlchemy 2.1+ from defaulting to psycopg (v3) when this project
    depends on psycopg2-binary.
    """
    if database_url.startswith("postgres://"):
        return "postgresql+psycopg2://" + database_url[len("postgres://") :]
    if database_url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + database_url[len("postgresql://") :]
    return database_url


def create_db_engine(database_url: str):
    """Create a SQLAlchemy engine with dialect-aware pooling configuration."""
    normalized_url = normalize_database_url(database_url)
    if normalized_url.startswith("sqlite"):
        return create_engine(
            normalized_url,
            connect_args={"check_same_thread": False},
        )
    return create_engine(
        normalized_url,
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
