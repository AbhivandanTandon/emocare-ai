import asyncio
import logging
import time
import threading
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.core.rate_limit import rate_limit_middleware
from app.core.security import validate_production_secrets
from app.db.engine import engine, init_db
from app.db.seed import ensure_default_admin
from app.services.escalation import run_outbox_worker, run_redis_alert_listener

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("emocare")

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _allowed_origins() -> list[str]:
    origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "https://localhost:3000",
    ]
    # Accept one or more comma-separated frontend origins. FRONTEND_URL is
    # included as a fallback so a correct URL there still works if
    # FRONTEND_ORIGIN was left blank or mistyped in deployment settings.
    for configured in (settings.FRONTEND_ORIGIN, settings.FRONTEND_URL):
        for origin in configured.split(","):
            origin = origin.strip().rstrip("/")
            if origin and origin not in origins:
                origins.append(origin)
    return origins


@asynccontextmanager
async def lifespan(_: FastAPI):
    validate_production_secrets()
    logger.info("Initializing database...")
    await init_db()
    await ensure_default_admin()

    stop_event = asyncio.Event()
    bg_tasks = [
        asyncio.create_task(run_redis_alert_listener(stop_event)),
        asyncio.create_task(run_outbox_worker(stop_event)),
    ]

    if settings.ML_SERVICE_URL:
        logger.info("Using remote ML inference service at %s", settings.ML_SERVICE_URL)
    else:
        logger.info("Database ready. Loading ML models in background thread...")

        def _load_models_bg():
            try:
                from app.ml.model_loader import load_models
                from app.ml.rag import load_rag
                load_models()
                load_rag()
                try:
                    from app.ml.audio_inference import get_asr
                    get_asr()
                except Exception:
                    logger.exception(
                        "Whisper ASR failed to load; audio transcription is unavailable until this is fixed."
                    )
                logger.info("EmoCare AI ML models fully loaded and ready.")
            except Exception as e:
                logger.error("Failed to load ML models: %s", e)

        t = threading.Thread(target=_load_models_bg, daemon=True)
        t.start()
        logger.info("EmoCare AI startup complete — models loading in background.")

    yield

    stop_event.set()
    for task in bg_tasks:
        task.cancel()
    await asyncio.gather(*bg_tasks, return_exceptions=True)
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="EmoCare AI",
        version="1.0.0",
        docs_url="/api/docs",
        lifespan=lifespan,
    )

    allowed_origins = _allowed_origins()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def request_context_csrf_and_headers(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())

        # CSRF Origin verification for cookie-authenticated state-changing requests
        if (
            request.method not in _SAFE_METHODS
            and request.url.path.startswith("/api/")
            and request.cookies.get("access_token")
            and not request.headers.get("Authorization")
        ):
            origin = (request.headers.get("Origin") or "").rstrip("/")
            if origin and origin not in allowed_origins:
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Cross-origin request blocked."},
                    headers={"X-Request-ID": request_id},
                )

        response = await rate_limit_middleware(request, call_next)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-Permitted-Cross-Domain-Policies"] = "none"
        return response

    from app.api.routes import admin, appointments, auth, chat, users

    app.include_router(auth.router,         prefix="/api")
    app.include_router(chat.router,         prefix="/api")
    app.include_router(admin.router,        prefix="/api")
    app.include_router(appointments.router, prefix="/api")
    app.include_router(users.router,        prefix="/api")

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "service": "emocare-ai"}

    _readyz_cache = {"db_ok": False, "checked_at": 0.0}

    @app.get("/api/readyz")
    async def readyz():
        # Avoid a Neon round-trip on every readiness probe.
        if time.monotonic() - _readyz_cache["checked_at"] < 15:
            db_ok = _readyz_cache["db_ok"]
        else:
            db_ok = False
            try:
                async with engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))
                db_ok = True
            except Exception as e:
                logger.error("Readiness DB check failed: %s", e)
            _readyz_cache.update(db_ok=db_ok, checked_at=time.monotonic())

        if settings.ML_SERVICE_URL:
            ml_ok = True
            kb_ok = True
        else:
            from app.ml.model_loader import models_ready
            from app.ml.rag import rag_ready
            ml_ok = models_ready()
            kb_ok = rag_ready()

        ready = db_ok and ml_ok and kb_ok
        payload = {
            "status": "ready" if ready else "not_ready",
            "mode": "remote_ml" if settings.ML_SERVICE_URL else "in_process_ml",
            "checks": {"database": db_ok, "ml_models": ml_ok, "rag": kb_ok},
        }
        return JSONResponse(status_code=200 if ready else 503, content=payload)

    return app


app = create_app()
