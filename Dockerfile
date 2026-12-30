# Use official lightweight Python image matching the runtime version
FROM python:3.11-slim

# Set INSTALL_ML_DEPS=false for slim stateless API containers (when ML_SERVICE_URL is set).
ARG INSTALL_ML_DEPS=true

# Install minimal system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    $(if [ "$INSTALL_ML_DEPS" = "true" ]; then echo "ffmpeg libsndfile1"; fi) \
    && rm -rf /var/lib/apt/lists/*

# Create non-root runtime user
RUN groupadd -r emocare && useradd -r -g emocare -d /app -s /sbin/nologin emocare

WORKDIR /app

COPY backend/requirements.txt backend/requirements-api.txt ./backend/
RUN if [ "$INSTALL_ML_DEPS" = "true" ]; then \
      pip install --no-cache-dir -r backend/requirements.txt; \
    else \
      pip install --no-cache-dir -r backend/requirements-api.txt; \
    fi

COPY backend/ /app/backend/
COPY scripts/ /app/scripts/
RUN chmod +x /app/scripts/startup.sh && chown -R emocare:emocare /app

USER emocare

EXPOSE 7860

ENV PORT=7860
ENV PYTHONUNBUFFERED=1

CMD ["/app/scripts/startup.sh"]
