"""Hosted mode: a Streamable HTTP server for claude.ai web and mobile custom connectors.

Single-user deployment:
- The MCP endpoint lives under a secret URL path (MCP_SECRET), so only someone
  holding the full URL can call tools.
- WHOOP tokens are stored server-side and rotated automatically.
- The instance owner starts WHOOP OAuth at /auth using the connector secret.
"""
from __future__ import annotations

import contextlib
import secrets
from collections.abc import AsyncIterator
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import Mount, Route

from .client import TokenStore, WhoopAuthError, WhoopClient
from .tools import INSTRUCTIONS, register_tools

OAUTH_STATE_TTL = 600
SETUP_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}

SETUP_HTML = """<!doctype html>
<html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>WHOOP MCP</title>
<style>
body{font:16px/1.5 -apple-system,system-ui,sans-serif;max-width:560px;margin:40px auto;padding:0 16px;color:#111}
input,button{font:inherit;padding:8px}
</style></head><body>
<h1>WHOOP MCP</h1>
<p>Enter this deployment's connector secret to connect or reauthorize your WHOOP account.</p>
<form method="post" action="/auth">
<label for="secret">Connector secret</label>
<input type="password" id="secret" name="secret" autocomplete="current-password" required>
<button type="submit">Connect WHOOP</button>
</form>
</body></html>
"""


def build_app(
    client_id: str,
    client_secret: str,
    public_url: str,
    mcp_secret: str,
    token_store_path: str,
    bootstrap_refresh_token: str | None = None,
) -> Starlette:
    public_url = public_url.rstrip("/")
    redirect_uri = f"{public_url}/auth/callback"
    oauth_states: dict[str, float] = {}

    whoop = WhoopClient(
        client_id=client_id,
        client_secret=client_secret,
        token_store=TokenStore(token_store_path),
        bootstrap_refresh_token=bootstrap_refresh_token,
        auth_hint="Visit /auth on your server to reconnect WHOOP.",
    )

    mcp = FastMCP(
        "whoop",
        instructions=INSTRUCTIONS,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    register_tools(mcp, whoop)

    async def setup(_request: Request) -> HTMLResponse:
        return HTMLResponse(SETUP_HTML, headers=SETUP_HEADERS)

    async def auth_start(request: Request) -> HTMLResponse | RedirectResponse:
        async with request.form() as form:
            submitted_secret = form.get("secret")
        if not isinstance(submitted_secret, str) or not secrets.compare_digest(
            submitted_secret.encode(), mcp_secret.encode()
        ):
            return HTMLResponse(
                "<h1>Incorrect connector secret</h1><p><a href='/auth'>Try again</a></p>",
                status_code=403,
                headers=SETUP_HEADERS,
            )

        now = datetime.now(timezone.utc).timestamp()
        for old_state, expires_at in list(oauth_states.items()):
            if expires_at <= now:
                del oauth_states[old_state]
        state = secrets.token_urlsafe(16)
        oauth_states[state] = now + OAUTH_STATE_TTL
        return RedirectResponse(
            whoop.authorize_url(redirect_uri, state),
            status_code=303,
            headers=SETUP_HEADERS,
        )

    async def auth_callback(request: Request) -> HTMLResponse:
        code = request.query_params.get("code")
        state = request.query_params.get("state", "")
        expires_at = oauth_states.pop(state, 0)
        if not code or expires_at <= datetime.now(timezone.utc).timestamp():
            return HTMLResponse(
                "<h1>Authorization expired or was declined.</h1><p><a href='/auth'>Try again</a></p>",
                status_code=400,
                headers=SETUP_HEADERS,
            )
        try:
            await whoop.exchange_code(code, redirect_uri)
        except WhoopAuthError:
            return HTMLResponse(
                "<h1>WHOOP authorization failed.</h1><p>Check the app credentials and callback URL.</p>",
                status_code=400,
                headers=SETUP_HEADERS,
            )
        return HTMLResponse(
            "<h1>Connected.</h1><p>WHOOP is now linked to this MCP server. "
            "You can close this tab and return to your MCP client.</p>",
            headers=SETUP_HEADERS,
        )

    async def health(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True})

    mcp_app = mcp.streamable_http_app()

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with mcp_app.router.lifespan_context(app):
            try:
                yield
            finally:
                await whoop.aclose()

    return Starlette(
        debug=False,
        routes=[
            Route("/", setup),
            Route("/auth", setup),
            Route("/auth", auth_start, methods=["POST"]),
            Route("/auth/callback", auth_callback),
            Route("/health", health),
            Mount(f"/{mcp_secret}", app=mcp_app),
        ],
        lifespan=lifespan,
    )


def app_from_env() -> Starlette:
    """Build the hosted app from environment variables, or exit with a clear message."""
    import os

    from dotenv import load_dotenv

    load_dotenv()
    client_id = os.environ.get("WHOOP_CLIENT_ID", "")
    client_secret = os.environ.get("WHOOP_CLIENT_SECRET", "")
    public_url = os.environ.get("PUBLIC_URL", "").rstrip("/")
    mcp_secret = os.environ.get("MCP_SECRET", "")

    if not client_id or not client_secret:
        raise SystemExit("WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET are required.")
    if not public_url:
        raise SystemExit("PUBLIC_URL is required (your deployed https URL, no trailing slash).")
    if not mcp_secret or len(mcp_secret) < 24:
        raise SystemExit(
            "MCP_SECRET must be set to a long random string (>=24 chars). "
            'Generate with: python -c "import secrets; print(secrets.token_urlsafe(32))"'
        )
    return build_app(
        client_id=client_id,
        client_secret=client_secret,
        public_url=public_url,
        mcp_secret=mcp_secret,
        token_store_path=os.environ.get("TOKEN_STORE_PATH", "./tokens.json"),
        bootstrap_refresh_token=os.environ.get("WHOOP_REFRESH_TOKEN") or None,
    )


def run_hosted() -> None:
    import os

    import uvicorn

    uvicorn.run(
        app_from_env(),
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8080")),
        access_log=False,
    )
