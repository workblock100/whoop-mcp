"""Hosted-mode entry point, kept for Docker, Fly.io and earlier installs.

`python server.py` runs the Streamable HTTP server described in the README's
hosted section. Local installs use the `whoop-mcp` command instead.
"""
from whoop_mcp.hosted import app_from_env, run_hosted

app = app_from_env()

if __name__ == "__main__":
    run_hosted()
