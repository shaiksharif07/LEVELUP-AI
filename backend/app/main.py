import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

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
from app.core.redis_client import close_redis_pool, init_redis_pool, ping_redis

# Track application start time in UTC
app_start_time = datetime.now(timezone.utc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize structured logs
    setup_logging()
    # Fail fast on insecure secrets outside dev/test environments
    settings.validate_security_settings()
    logging.info("Starting up LEVELUP AI backend application...")

    # Initialize shared Redis ConnectionPool (lazy socket creation — safe if Redis is temporarily down)
    init_redis_pool()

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
    close_redis_pool()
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

    # 2. Redis Connection check (shared pool)
    redis_healthy, redis_latency = ping_redis()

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
    Readiness probe validating database, Redis, scheduler (when enabled), and outbox status.
    """
    import time

    start_db = time.perf_counter()
    db_healthy = verify_db_connection(db)
    db_latency = round((time.perf_counter() - start_db) * 1000, 2) if db_healthy else None

    redis_healthy, redis_latency_raw = ping_redis()
    redis_latency = round(redis_latency_raw, 2) if redis_latency_raw is not None else None

    # Scheduler is optional inside API workers (runs in a dedicated worker container)
    if settings.ENABLE_SCHEDULER:
        sched = getattr(app.state, "scheduler", None)
        scheduler_running = bool(sched and sched.is_running())
        scheduler_status = "healthy" if scheduler_running else "unhealthy"
        scheduler_ready = scheduler_running
    else:
        scheduler_status = "disabled"
        scheduler_ready = True

    outbox_info: dict = {"status": "disabled"}
    if settings.OUTBOX_ENABLED and db_healthy:
        try:
            from app.repositories.outbox_repository import OutboxRepository

            summary = OutboxRepository().get_summary(db)
            outbox_info = {
                "status": "healthy",
                "pending": summary["pending"],
                "failed": summary["failed"],
                "expired_leases": summary["expired_leases"],
            }
        except Exception:
            outbox_info = {"status": "unhealthy"}

    ready = db_healthy and redis_healthy and scheduler_ready
    status_code = status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ready" if ready else "unready",
            "components": {
                "database": "healthy" if db_healthy else "unhealthy",
                "redis": "healthy" if redis_healthy else "unhealthy",
                "scheduler": scheduler_status,
                "outbox": outbox_info["status"],
            },
            "details": {
                "database_latency_ms": db_latency,
                "redis_latency_ms": redis_latency,
                "outbox": outbox_info,
            },
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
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
    redis_healthy, _ = ping_redis()
        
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
