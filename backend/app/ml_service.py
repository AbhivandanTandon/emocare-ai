"""
Standalone ML Inference Service (Phase 3 horizontal scaling split).

Run independently from the web API:
    uvicorn app.ml_service:app --host 0.0.0.0 --port 8001

Configure the main API with:
    ML_SERVICE_URL=http://ml-service:8001
"""
import asyncio
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.ml.audio_inference import run_audio_inference
from app.ml.model_loader import load_models, models_ready
from app.ml.rag import load_rag, query_kb, rag_ready
from app.ml.shap_engine import compute_text_shap
from app.ml.text_inference import run_text_inference

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("emocare.ml_service")


@asynccontextmanager
async def lifespan(_: FastAPI):
    def _warmup():
        try:
            load_models()
            load_rag()
            logger.info("ML service models and RAG ready.")
        except Exception as exc:
            logger.error("ML service warmup failed: %s", exc)

    threading.Thread(target=_warmup, daemon=True).start()
    yield


app = FastAPI(title="EmoCare AI ML Service", version="1.0.0", lifespan=lifespan)


class TextRequest(BaseModel):
    text: str


class AudioRequest(BaseModel):
    samples: list[float]


class RagRequest(BaseModel):
    query: str
    top_k: int = 3


def _ensure_ready():
    if not models_ready():
        raise HTTPException(
            status_code=503,
            detail="ML models are still loading.",
            headers={"Retry-After": "5"},
        )


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "service": "emocare-ml"}


@app.get("/readyz")
async def readyz():
    ml_ok = models_ready()
    kb_ok = rag_ready()
    ready = ml_ok and kb_ok
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "not_ready", "ml_models": ml_ok, "rag": kb_ok},
    )


@app.post("/v1/infer/text")
async def infer_text(body: TextRequest):
    _ensure_ready()
    return await asyncio.to_thread(run_text_inference, body.text)


@app.post("/v1/infer/audio")
async def infer_audio(body: AudioRequest):
    import numpy as np
    _ensure_ready()
    arr = np.asarray(body.samples, dtype=np.float32)
    return await asyncio.to_thread(run_audio_inference, arr)


@app.post("/v1/shap/text")
async def shap_text(body: TextRequest):
    _ensure_ready()
    return await asyncio.to_thread(compute_text_shap, body.text)


@app.post("/v1/rag/query")
async def rag_query(body: RagRequest):
    if not rag_ready():
        return []
    return await asyncio.to_thread(query_kb, body.query, body.top_k)
