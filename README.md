---
title: EmoCare AI Backend
emoji: 🧠
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# EmoCare AI

EmoCare AI is a multimodal mental-health wellness and clinical triage research platform combining text emotion classification (**RoBERTa**), speech/acoustic processing (**Whisper ASR + WavLM-Large**), explainable AI (**gradient×embedding token saliency**), evidence-based **CBT RAG (FAISS + Sentence-Transformers)**, and **Groq LLM** response generation with **C-SSRS aligned crisis escalation**.

> **Disclaimer:** EmoCare AI is a research prototype — **not** a licensed therapist or clinical diagnostic tool.  
> **Crisis Helplines (India):** Emergency `112` · Tele-MANAS `14416` (24/7) · iCall `9152987821` · Vandrevala Foundation `1860-2662-345` · AASRA `9820466627`

---

## Architecture Overview

```text
React + Vite Frontend (port 3000 dev / Vercel prod)
   │  HttpOnly Cookie Auth + Axios (withCredentials) + SSE Alerts
   ▼
FastAPI API Service (port 8000 host / 7860 container)
   ├── Middleware: CORS, Request-ID, Security Headers, Rate Limiter (Redis / in-memory)
   ├── Auth & Security: bcrypt, HS256 JWT (HttpOnly cookie or Bearer), per-user Fernet encryption
   ├── Routes: /auth, /chat, /users (intake, export, erasure), /appointments, /admin (stats, alerts, SSE, audit)
   ├── Durable Audit Logs + Out-of-band HMAC-signed Escalation Webhook
   ├──► PostgreSQL 16 (Alembic migrations, composite indexes, encrypted messages/audio fallback)
   ├──► Redis 7 (distributed rate limiting)
   ├──► S3 / KMS Object Storage (optional, when S3_BUCKET is set)
   ├──► Groq API (AsyncGroq + post-generation safety guardrail)
   └──► Standalone ML Inference Service (port 8001, optional via ML_SERVICE_URL)
           ├── RoBERTa Text Classifier (Neutral / Anxiety / Depression)
           ├── WavLM-Large + AttentivePool Audio Classifier (optional checkpoint)
           ├── Token Saliency (Gradient × Embedding)
           └── FAISS CBT Knowledge Base (82 clinical documents, all-MiniLM-L6-v2)
```

---

## Project Structure

```text
emocare-ai/
├── .github/workflows/ci.yml        # GitHub Actions (backend compile/pytest, frontend lint/build)
├── Dockerfile                      # API container image (python:3.11-slim, port 7860)
├── Dockerfile.ml                   # Standalone ML inference container image (port 8001)
├── docker-compose.prod.yml         # 5-service stack: postgres, redis, migrate, ml-service, api
├── commands.txt                    # Quick command cheat sheet
├── railway.json / Procfile         # PaaS deployment manifests
├── runtime.txt                     # Python runtime version (3.11.9)
├── scripts/
│   ├── build_knowledge_base.py     # Compiles 82 CBT docs -> FAISS index + metadata JSON
│   └── startup.sh                  # Optional S3 model download, Alembic migrations, uvicorn start
├── backend/
│   ├── alembic.ini / alembic/      # DB migrations (0001_initial_schema, 0002_audit_logs, 0003_webhook_outbox)
│   ├── requirements.txt            # Full runtime deps (API + in-process ML)
│   ├── requirements-api.txt        # Slim stateless API-only deps (when ML_SERVICE_URL is set)
│   ├── .env.example                # Backend environment variable template
│   ├── knowledge_base/             # faiss_cbt.index + cbt_metadata.json (82 docs)
│   ├── models/text_model/          # Fine-tuned RoBERTa weights & tokenizer
│   ├── tests/test_core.py          # Unit tests (auth, crypto, fusion, safety, rate limit, etc.)
│   └── app/
│       ├── main.py                 # FastAPI entrypoint, lifespan, CORS, middleware, /health & /readyz
│       ├── ml_service.py           # Standalone ML inference FastAPI service
│       ├── api/routes/             # admin.py, appointments.py, auth.py, chat.py, users.py
│       ├── core/                   # audit.py, config.py, email.py, groq.py, rate_limit.py, security.py
│       ├── db/                     # engine.py, models.py
│       ├── ml/                     # audio_inference.py, fusion.py, model_loader.py, rag.py, safety.py, shap_engine.py, text_inference.py
│       └── services/               # chat_service.py, escalation.py, storage.py
└── frontend/
    ├── vercel.json                 # SPA rewrites & HTTP security headers
    ├── vite.config.js              # Dev server (port 3000) & /api proxy
    ├── package.json
    └── src/
        ├── App.jsx                 # Lazy-loaded routes, role guards, ErrorBoundary, /auth/me check
        ├── api/client.js           # Axios client (withCredentials, 401/429/503 interceptors)
        ├── store/                  # authStore.js (cookie-backed), chatStore.js
        ├── components/             # AudioRecorder, AppointmentCalendar, BookAppointmentModal, ConversationList, ErrorBoundary, Logo, MessageBubble, PrivacyModal, ShapHeatmap, Sidebar
        └── pages/                  # Login, Register, IntakeForm, Chat, DoctorDashboard, AdminDashboard
```

---

## Key Features

- **Multimodal Emotion Triage & XAI:** Weighted late fusion (RoBERTa text `0.55` + WavLM audio `0.45`) with Shannon entropy, Jensen-Shannon divergence, prediction margin, cross-modal agreement flags, and token-level saliency heatmaps.
- **Safety & Crisis Escalation:** Multilingual (English, Hinglish, Devanagari) + obfuscation-aware C-SSRS keyword detection, post-generation LLM output filtering that guarantees helplines on `High`/`Imminent` responses, PHI-free `Alert` metadata, real-time Redis Pub/Sub SSE alert streaming (`/api/admin/alerts/stream`), and durable `webhook_outbox` retries with HMAC-SHA256 signatures.
- **Security & Privacy:** `HttpOnly` cookie JWT auth with `jti` revocation (plus Bearer fallback for API clients), CSRF `Origin` checks, per-user HKDF-SHA256 Fernet encryption (`v1:` prefix with legacy fallback), HTML-escaped transactional emails, proxy-aware Redis/in-memory rate limiting, upload size/MIME validation, security headers + CSP, `X-Request-ID` tracing, non-root Docker containers, API-key-protected `ml-service`, and durable `audit_logs`.
- **DPDP / GDPR Compliance:** `GET /api/users/export` (data portability JSON export) and `DELETE /api/users/me` (full erasure including external S3 audio objects), exposed in the frontend **Privacy & Data** modal.
- **Storage & Scalability:** One-shot Alembic migrations with composite indexes, configurable DB pool sizing, pluggable S3/KMS audio storage (falls back to encrypted DB inline storage when `S3_BUCKET` is unset), and optional slim API + decoupled `ml-service` (including `ffmpeg` + Whisper ASR).

---

## How to Run

### Option A: Docker Compose (Recommended for full stack)

1. Create a root `.env` file (`emocare-ai/.env`) with `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `SECRET_KEY`, `ENCRYPTION_KEY`, `GROQ_API_KEY`, and `FRONTEND_ORIGIN`.
2. Build and start all 5 services (`postgres`, `redis`, `migrate`, `ml-service`, `api`):
   ```bash
   docker compose -f docker-compose.prod.yml up -d --build
   ```
   *(Note: `migrate` runs `alembic upgrade head` once and exits `0` — that is normal.)*
3. Verify health & readiness:
   ```bash
   curl http://localhost:8000/api/health
   curl http://localhost:8000/api/readyz
   ```
4. Start the frontend:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
   Open `http://localhost:3000`.

### Option B: Local Dev (Without Docker)

#### Backend
```bash
cd backend
source venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env   # fill in DATABASE_URL, SECRET_KEY, ENCRYPTION_KEY, GROQ_API_KEY
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```
API docs are available at `http://localhost:8000/api/docs`.

#### Optional Standalone ML Service (separate terminal)
```bash
cd backend
source venv/bin/activate
python -m uvicorn app.ml_service:app --host 0.0.0.0 --port 8001
```
Set `ML_SERVICE_URL=http://localhost:8001` (and optionally `ML_SERVICE_API_KEY`) in `backend/.env`.

#### Frontend
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000` (Vite proxies `/api` to `http://localhost:8000`).

---

## Testing & CI

```bash
# Backend unit tests
cd backend && source venv/bin/activate && python -m pytest -q tests

# Frontend lint & production build
cd frontend && npm run lint && npm run build
```

GitHub Actions (`.github/workflows/ci.yml`) runs backend compile checks, `pytest`, frontend `eslint`, and `vite build` on every push and PR to `main`.

See [`commands.txt`](commands.txt) for a full day-to-day command cheat sheet.
