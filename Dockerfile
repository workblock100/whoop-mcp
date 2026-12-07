FROM python:3.15-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TOKEN_STORE_PATH=/data/tokens.json

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY whoop_mcp ./whoop_mcp
COPY server.py ./

# Runs as root so a Fly.io volume mounted at /data stays writable.
RUN mkdir -p /data

EXPOSE 8080

CMD ["python", "server.py"]
