# ChrisDispatch app image — single-tenant Linux deployment (2C2G VPS).
# Frontend is pre-built (web/dist) and self-served by FastAPI; no Node in the runtime image.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Lean runtime deps (no pytest). ortools 9.15 ships cp312 manylinux wheels — no compiler needed.
COPY scripts/portable-requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
COPY web/dist ./web/dist

EXPOSE 8080

# Bind 0.0.0.0 inside the container; only the reverse proxy publishes a public port.
# This overrides the hardcoded 127.0.0.1 in app/__main__.py without touching app code.
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]