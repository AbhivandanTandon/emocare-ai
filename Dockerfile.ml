FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libsndfile1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create non-root runtime user (with writable HF cache dir)
RUN groupadd -r emocare && useradd -r -g emocare -d /app -s /sbin/nologin emocare \
    && mkdir -p /app/.cache/huggingface

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ /app/backend/
RUN chown -R emocare:emocare /app

WORKDIR /app/backend

USER emocare

ENV PORT=8001
ENV PYTHONUNBUFFERED=1
ENV HF_HOME=/app/.cache/huggingface

EXPOSE 8001

CMD ["uvicorn", "app.ml_service:app", "--host", "0.0.0.0", "--port", "8001"]
