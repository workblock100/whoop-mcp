FROM python:3.15-slim

# The publish workflow (.github/workflows/docker-publish.yml, OCI_METADATA) sets the same keys
# on the GHCR image; keep the two in step. These also label local and Fly.io builds.
LABEL org.opencontainers.image.title="whoop-mcp" \
      org.opencontainers.image.description="Read-only MCP server for your own WHOOP data, in hosted mode (Streamable HTTP) for claude.ai custom connectors. Independent project, not affiliated with WHOOP, Inc." \
      org.opencontainers.image.source="https://github.com/workblock100/whoop-mcp" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.documentation="https://github.com/workblock100/whoop-mcp/blob/main/docs/hosted-docker.md"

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

# /health answers {"ok":true} without the connector secret and isn't access-logged.
# http.client rather than urllib, so an HTTP_PROXY setting can't send the check elsewhere.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import http.client, os, sys; c = http.client.HTTPConnection('127.0.0.1', int(os.environ.get('PORT', '8080')), timeout=4); c.request('GET', '/health'); sys.exit(c.getresponse().status != 200)"]

CMD ["python", "server.py"]
