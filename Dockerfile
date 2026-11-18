# Railway / Render / any Docker host — the same image runs everywhere.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# dependencies first so the layer caches across code changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8765

# PORT is injected by Railway and Render; 8765 is the local default.
CMD ["sh", "-c", "uvicorn sentinel.app.server:app --host 0.0.0.0 --port ${PORT:-8765}"]
