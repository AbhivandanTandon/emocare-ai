import logging
import os
import threading
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.core.rate_limit import rate_limit_middleware
from app.db.engine import engine, init_db
from app.ml.model_loader import models_ready
from app.ml.rag import rag_ready

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("emocare")


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info("Initializing database...")
    await init_db()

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
                logger.info("EmoCare AI ML models fully loaded and ready.")
            except Exception as e:
                logger.error("Failed to load ML models: %s", e)

        t = threading.Thread(target=_load_models_bg, daemon=True)
        t.start()
        logger.info("EmoCare AI startup complete — models loading in background.")
    yield
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="EmoCare AI",
        version="1.0.0",
        docs_url="/api/docs",
        lifespan=lifespan,
    )

    frontend_origin = os.getenv("FRONTEND_ORIGIN", "")
    allowed_origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "https://localhost:3000",
    ]
    if frontend_origin:
        allowed_origins.append(frontend_origin)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def request_context_and_headers(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        response = await rate_limit_middleware(request, call_next)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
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

    @app.get("/api/readyz")
    async def readyz():
        db_ok = False
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception as e:
            logger.error("Readiness DB check failed: %s", e)

        ml_ok = True if settings.ML_SERVICE_URL else models_ready()
        kb_ok = True if settings.ML_SERVICE_URL else rag_ready()
        ready = db_ok and ml_ok and kb_ok
        payload = {
            "status": "ready" if ready else "not_ready",
            "mode": "remote_ml" if settings.ML_SERVICE_URL else "in_process_ml",
            "checks": {"database": db_ok, "ml_models": ml_ok, "rag": kb_ok},
        }
        return JSONResponse(status_code=200 if ready else 503, content=payload)

    return app


app = create_app()
