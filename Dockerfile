# python:3.15-slim, pinned to the digest that tag pointed to on 2026-12-09, so every build starts
# from the same base. Dependabot's docker entry (.github/dependabot.yml) moves the digest when
# the tag gets a new image, and the tag when a new Python version comes out.
FROM python:3.15-slim@sha256:41ffdbb4535cfbbf0217721cee1e491b961b3e72f2bd53b5504317a11f3ad381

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

# The server runs as this user (docker-entrypoint.sh switches to it), and only /data is its.
# The IDs are fixed so a bind-mounted folder can be given to 10001:10001 on the host.
RUN groupadd --system --gid 10001 whoop \
    && useradd --system --uid 10001 --gid whoop --no-create-home --shell /usr/sbin/nologin whoop \
    && mkdir /data \
    && chown whoop:whoop /data \
    && chmod 0700 /data

# Every package, dependencies of dependencies too, at the version and file hashes in
# requirements-lock.txt: pip refuses anything else. Wheels only, so no package's build code
# runs here.
COPY requirements-lock.txt .
RUN pip install --require-hashes --only-binary=:all: -r requirements-lock.txt

COPY whoop_mcp ./whoop_mcp
COPY server.py ./
COPY docker-entrypoint.sh /usr/local/bin/

EXPOSE 8080

# /health answers {"ok":true} without the connector secret and isn't access-logged.
# http.client rather than urllib, so an HTTP_PROXY setting can't send the check elsewhere.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import http.client, os, sys; c = http.client.HTTPConnection('127.0.0.1', int(os.environ.get('PORT', '8080')), timeout=4); c.request('GET', '/health'); sys.exit(c.getresponse().status != 200)"]

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["python", "server.py"]
