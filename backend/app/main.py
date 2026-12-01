import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy import text
from app.auth import require_auth
from app.config import settings
from app.db import SessionLocal, engine
from app.models import User

from app.routers import audit, auth, calendar, customers, dashboard, imports, inventory, purchasing, reports, settings as settings_router, suppliers
from app.billing_router import router as billing_router
from app.services.import_watcher import run_import_watcher_loop
from app.services.notifications import (
    retry_pending_low_stock_alerts,
    seconds_until_next_expiry_check,
    send_near_expiry_summary,
)

logger = logging.getLogger(__name__)


DEMO_PASSWORD_HASH = "438342e915d61566f9d9b27b3025b900:8e648e3e9dae842b3a771e17c385ad338657592655370e9e1c2fe2948a1c5349"


def validate_production_settings(db=None) -> None:
    """Refuse to boot in production mode if demo or placeholder secrets are configured."""
    if settings.app_env != "production":
        return
    if "replace_with" in settings.token_secret or len(settings.token_secret) < 32:
        raise SystemExit("FATAL: TOKEN_SECRET is a placeholder or too short for production use.")
    if settings.app_password_hash == DEMO_PASSWORD_HASH:
        raise SystemExit("FATAL: demo APP_PASSWORD_HASH detected with APP_ENV=production. Replace or remove the demo hash.")
    if db is not None:
        demo_user = db.scalar(select(User.id).where(User.is_active.is_(True), User.password_hash == DEMO_PASSWORD_HASH).limit(1))
        if demo_user is not None:
            raise SystemExit("FATAL: an active user still has the starter demo password. Change it before running with APP_ENV=production.")
    logger.info("Production mode active; demo credential checks passed")


@asynccontextmanager
async def lifespan(_app):
    with SessionLocal() as db:
        if settings.app_username and settings.app_password_hash:
            admin = db.scalar(select(User).where(User.role == "admin"))
            if admin is None:
                db.add(User(username=settings.app_username, password_hash=settings.app_password_hash, role="admin"))
                db.commit()
        validate_production_settings(db)
    expiry_task = None
    if settings.aws_sns_topic_arn:
        async def daily_expiry_notifications():
            while True:
                await asyncio.sleep(seconds_until_next_expiry_check())
                try:
                    await asyncio.to_thread(retry_pending_low_stock_alerts)
                    await asyncio.to_thread(send_near_expiry_summary)
                except Exception:
                    logger.exception("Could not process scheduled SNS notifications")

        expiry_task = asyncio.create_task(daily_expiry_notifications(), name="sns-near-expiry-alerts")
        logger.info("SNS alerts enabled; daily near-expiry summary is scheduled for 09:00 Asia/Kolkata")
    else:
        logger.info("SNS alerts are disabled; configure AWS_SNS_TOPIC_ARN to enable low-stock and expiry SMS")
    watcher_task = None
    if settings.import_watch_dir.strip():
        watcher_task = asyncio.create_task(run_import_watcher_loop(), name="import-watch-folder")
    try:
        yield
    finally:
        if watcher_task:
            watcher_task.cancel()
            with suppress(asyncio.CancelledError):
                await watcher_task
        if expiry_task:
            expiry_task.cancel()
            with suppress(asyncio.CancelledError):
                await expiry_task


_docs_kwargs = {} if settings.app_env != "production" else {"docs_url": None, "redoc_url": None, "openapi_url": None}
app = FastAPI(title="Medicine Inventory API", version="1.0.0", lifespan=lifespan, **_docs_kwargs)
origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
if origins:
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Content-Type", "Authorization"],
        expose_headers=["X-Total-Count"])
app.include_router(auth.router, prefix="/api")
protected = [Depends(require_auth)]
app.include_router(inventory.router, prefix="/api", dependencies=protected)
app.include_router(dashboard.router, prefix="/api", dependencies=protected)
app.include_router(imports.router, prefix="/api", dependencies=protected)
app.include_router(suppliers.router, prefix="/api", dependencies=protected)
app.include_router(calendar.router, prefix="/api", dependencies=protected)
app.include_router(billing_router, prefix="/api", dependencies=protected)
app.include_router(settings_router.router, prefix="/api", dependencies=protected)
app.include_router(customers.router, prefix="/api", dependencies=protected)
app.include_router(purchasing.router, prefix="/api", dependencies=protected)
app.include_router(reports.router, prefix="/api", dependencies=protected)
app.include_router(audit.router, prefix="/api", dependencies=protected)



@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    return response


@app.get("/health")
def health():
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok"}
