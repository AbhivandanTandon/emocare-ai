FROM python:3.11-slim

RUN apt-get update && apt-get install -y \
    ffmpeg \
    libsndfile1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ /app/backend/

WORKDIR /app/backend

ENV PORT=8001
ENV PYTHONUNBUFFERED=1

EXPOSE 8001

CMD ["uvicorn", "app.ml_service:app", "--host", "0.0.0.0", "--port", "8001"]
