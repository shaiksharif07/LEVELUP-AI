import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import redis
from fastapi import Depends, FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.router import api_router
from app.core.config import settings
from app.core.database import verify_db_connection
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.middleware import register_middlewares

# Track application start time in UTC
app_start_time = datetime.now(timezone.utc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize structured logs
    setup_logging()
    # Fail fast on insecure secrets outside dev/test environments
    settings.validate_security_settings()
    logging.info("Starting up LEVELUP AI backend application...")

    # Register event bus subscribers
    from app.core.events.subscribers import register_all_subscribers
    register_all_subscribers()

    # Start APScheduler only when explicitly enabled (prevents duplicate jobs across workers)
    scheduler_bootstrap = None
    if settings.ENABLE_SCHEDULER:
        from app.scheduler.bootstrap import SchedulerBootstrap
        scheduler_bootstrap = SchedulerBootstrap()
        scheduler_bootstrap.bootstrap()
        app.state.scheduler = scheduler_bootstrap.scheduler
        logging.info("Background scheduler started (ENABLE_SCHEDULER=true).")

    yield

    if scheduler_bootstrap is not None:
        scheduler_bootstrap.shutdown()
        logging.info("Background scheduler stopped.")
    logging.info("Shutting down LEVELUP AI backend application...")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.0.0",
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
    lifespan=lifespan,
)

# Register custom middlewares (Correlation ID, Security Headers, Logging)
register_middlewares(app)

# Register custom exception handlers
register_exception_handlers(app)

# CORS middleware integration
cors_origins = settings.parsed_cors_origins
if cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[str(origin) for origin in cors_origins],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# Register API Router
app.include_router(api_router, prefix="/api/v1")


class CheckDetail(BaseModel):
    status: str
    latency_ms: float | None = None


class ChecksResponse(BaseModel):
    database: CheckDetail
    redis: CheckDetail


class HealthResponse(BaseModel):
    status: str
    version: str
    uptime: str
    checks: ChecksResponse


@app.get(
    "/health",
    tags=["System"],
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Operational Health Check",
)
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    """
    Performs connection status queries on Postgres database and Redis,
    and returns current application version and uptime.
    """
    import time

    # 1. Database Connection check
    start_db = time.perf_counter()
    db_healthy = verify_db_connection(db)
    db_latency = (time.perf_counter() - start_db) * 1000 if db_healthy else None

    # 2. Redis Connection check
    start_redis = time.perf_counter()
    try:
        r = redis.from_url(settings.REDIS_URL, socket_connect_timeout=1)
        r.ping()
        redis_healthy = True
        redis_latency = (time.perf_counter() - start_redis) * 1000
    except Exception:
        redis_healthy = False
        redis_latency = None

    # Compute overall status
    overall_status = "healthy" if (db_healthy and redis_healthy) else "unhealthy"

    # Compute uptime
    uptime_duration = datetime.now(timezone.utc) - app_start_time
    days = uptime_duration.days
    hours, remainder = divmod(uptime_duration.seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    uptime_str = f"{days}d {hours}h {minutes}m {seconds}s"

    return HealthResponse(
        status=overall_status,
        version="1.0.0",
        uptime=uptime_str,
        checks=ChecksResponse(
            database=CheckDetail(
                status="healthy" if db_healthy else "unhealthy",
                latency_ms=round(db_latency, 2) if db_latency is not None else None
            ),
            redis=CheckDetail(
                status="healthy" if redis_healthy else "unhealthy",
                latency_ms=round(redis_latency, 2) if redis_latency is not None else None
            )
        )
    )


@app.get("/health/live", tags=["System"], status_code=status.HTTP_200_OK)
def health_live() -> dict:
    """
    Liveliness probe confirming that the application container is running.
    """
    return {
        "status": "alive",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@app.get("/health/ready", tags=["System"])
def health_ready(db: Session = Depends(get_db)) -> JSONResponse:
    """
    Readiness probe validating postgres database and redis cache viability.
    """
    db_healthy = verify_db_connection(db)
    
    try:
        r = redis.from_url(settings.REDIS_URL, socket_connect_timeout=1)
        r.ping()
        redis_healthy = True
    except Exception:
        redis_healthy = False
        
    status_code = status.HTTP_200_OK if (db_healthy and redis_healthy) else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ready" if (db_healthy and redis_healthy) else "unready",
            "components": {
                "database": "healthy" if db_healthy else "unhealthy",
                "redis": "healthy" if redis_healthy else "unhealthy"
            },
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    )


@app.get("/health/db", tags=["System"])
def health_db(db: Session = Depends(get_db)) -> JSONResponse:
    """
    Detailed postgres database connection health check including latency tracking.
    """
    import time
    start = time.perf_counter()
    db_healthy = verify_db_connection(db)
    latency = (time.perf_counter() - start) * 1000
    
    status_code = status.HTTP_200_OK if db_healthy else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "healthy" if db_healthy else "unhealthy",
            "component": "database",
            "details": {
                "latency_ms": round(latency, 2)
            },
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    )


@app.get("/health/cache", tags=["System"])
def health_cache() -> JSONResponse:
    """
    Detailed redis connection health check.
    """
    try:
        r = redis.from_url(settings.REDIS_URL, socket_connect_timeout=1)
        r.ping()
        redis_healthy = True
    except Exception:
        redis_healthy = False
        
    status_code = status.HTTP_200_OK if redis_healthy else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "healthy" if redis_healthy else "unhealthy",
            "component": "cache",
            "details": {
                "type": "redis"
            },
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    )
