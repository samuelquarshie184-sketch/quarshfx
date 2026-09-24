# QUARSHFX Intelligence — production Dockerfile.
# Slim Python image, non-root user, gunicorn+uvicorn workers.
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=production

WORKDIR /app

# System deps (numpy wheels are self-contained, but keep build tools minimal).
RUN apt-get update && apt-get install -y --no-install-recommends \
    libexpat1 curl && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy app (static assets + templates + code)
COPY . .

# Persistent data dir for SQLite + ML model (mount a volume here on deploy)
RUN mkdir -p /app/data && \
    useradd -m -u 1001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -f http://localhost:8000/api/health || exit 1

# Single uvicorn worker: CORRECT for this app (background scheduler +
# SQLite must not be duplicated across processes; multi-worker would fire
# duplicate trades/notifications). The Procfile/render/railway all match this.
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --timeout-keep-alive 30"]
