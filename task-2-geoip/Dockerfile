# syntax=docker/dockerfile:1

# --- Build stage: install dependencies into an isolated prefix -----------------
# Multi-stage keeps pip, its cache and build leftovers out of the final image.
FROM python:3.12-alpine AS builder

WORKDIR /build
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# --- Runtime stage -------------------------------------------------------------
# Alpine base: ~50 MB with Python instead of ~1 GB for python:3.12.
FROM python:3.12-alpine

# Unbuffered stdout so logs reach `docker logs` immediately; no .pyc clutter.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    GEOIP_DB_PATH=/data/geoip.db

COPY --from=builder /install /usr/local
COPY geoip_collector.py /app/

# Non-root user: a compromised process cannot modify the image or escalate.
RUN addgroup -S -g 10001 geoip \
    && adduser -S -u 10001 -G geoip -H -s /sbin/nologin geoip \
    && mkdir -p /data \
    && chown geoip:geoip /data

USER geoip
WORKDIR /app
VOLUME ["/data"]

# Healthy = database file exists and was written within the last 3 intervals.
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, sys, time; p = os.environ['GEOIP_DB_PATH']; sys.exit(0 if os.path.exists(p) and time.time() - os.path.getmtime(p) < 180 else 1)"

ENTRYPOINT ["python", "geoip_collector.py"]
