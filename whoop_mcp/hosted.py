"""Hosted mode: a Streamable HTTP server for claude.ai web and mobile custom connectors.

Single-user deployment:
- The MCP endpoint lives under a secret URL path (MCP_SECRET), so only someone
  holding the full URL can call tools.
- WHOOP tokens are stored server-side and rotated automatically.
- The instance owner starts WHOOP OAuth at /auth using the connector secret.
- The MCP endpoint answers only requests addressed to PUBLIC_URL's host (or another host the
  owner lists), so a web page that points its own domain at this server can't use it.
"""
from __future__ import annotations

import contextlib
import re
import secrets
from collections.abc import AsyncIterator, Sequence
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.types import ASGIApp, Receive, Scope, Send

from . import log
from .client import TokenStore, WhoopAuthError, WhoopClient
from .config import write_private_json
from .resources import register_resources
from .tools import INSTRUCTIONS, register_tools

OAUTH_STATE_TTL = 600
# A placeholder typed by hand ("changeme" three times) passes the length check. Fewer than
# 8 different characters turn up in under 1 in 10**32 values of secrets.token_urlsafe(32)
# (43 characters) and about 1 in 10**19 of `openssl rand -hex 32` (64 characters).
MIN_SECRET_CHARACTERS = 8
# An EXTRA_ALLOWED_HOSTS entry: a host name or IP address as a Host header carries it, with
# an optional port.
HOST_ENTRY = re.compile(r"(?:[a-z0-9._-]+|\[[0-9a-f:.]+\])(?::[0-9]+)?")
STATE_COOKIE = "whoop_mcp_oauth_state"
# The setup form sends one short field. Starlette's defaults accept up to 1000 fields of 1 MB
# each, held in memory, and file uploads of any size, all before the secret is checked.
AUTH_FORM_LIMITS = {"max_files": 0, "max_fields": 5, "max_part_size": 4096}
SETUP_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}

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


def host_patterns(public_url: str, extra_hosts: Sequence[str] = ()) -> list[str]:
    """The Host header values the MCP endpoint accepts, in the MCP SDK's pattern format.

    PUBLIC_URL's host and each extra host without a port are accepted on any port, since a
    proxy may add or drop one; an extra host given with a port only on that port.
    """
    public_host = urlsplit(public_url).hostname
    if not public_host:
        raise ValueError("PUBLIC_URL must be a full address such as https://whoop.example.com.")
    if ":" in public_host:  # an IPv6 address, which a Host header puts in brackets
        public_host = f"[{public_host}]"
    patterns: list[str] = []
    for host in (public_host, *extra_hosts):
        patterns.append(host)
        if ":" not in host.rpartition("]")[2]:
            patterns.append(f"{host}:*")
    return patterns


def _without_origin(app: ASGIApp) -> ASGIApp:
    """Hide the Origin header from the MCP SDK's request check, leaving its Host check on.

    The SDK refuses any Origin it isn't given, and hosted clients send their own: Claude's
    connector docs list a strict Origin check as a cause of failed connections. The Host
    check is what stops DNS rebinding, and a page on another site can't send a JSON POST
    here without CORS approval, which this server never gives.
    """

    async def handle(scope: Scope, receive: Receive, send: Send) -> None:
        headers = [(name, value) for name, value in scope["headers"] if name != b"origin"]
        await app({**scope, "headers": headers}, receive, send)

    return handle


def build_app(
    client_id: str,
    client_secret: str,
    public_url: str,
    mcp_secret: str,
    token_store_path: str,
    bootstrap_refresh_token: str | None = None,
    extra_hosts: Sequence[str] = (),
) -> Starlette:
    if not mcp_secret or "{" in mcp_secret or "}" in mcp_secret:
        # Starlette reads {name} in a route path as a parameter, which would turn that part
        # of the secret path into a wildcard.
        raise ValueError("MCP_SECRET must be a long random string without { or }.")
    log.register_secret(mcp_secret)
    public_url = public_url.rstrip("/")
    # Checked only on the MCP endpoint: /health answers the platform's own checks, which
    # may use any host name, and the sign-in pages already need the secret or the cookie.
    # A wrong Host gets 421 Misdirected Request.
    transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=host_patterns(public_url, extra_hosts),
    )
    redirect_uri = f"{public_url}/auth/callback"
    oauth_states: dict[str, float] = {}
    # The sign-in is tied to the browser that entered the secret (RFC 9700, section 2.1):
    # the callback must carry the same state in this cookie. __Host- makes browsers keep it
    # only when it is Secure, host-only and Path=/; plain-http test setups get a plain name.
    secure_cookie = public_url.startswith("https://")
    state_cookie = ("__Host-" if secure_cookie else "") + STATE_COOKIE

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
        transport_security=transport_security,
    )
    register_tools(mcp, whoop)
    register_resources(mcp)
    log.logger.info("hosted: the redirect URL to register with WHOOP is %s", redirect_uri)

    async def setup(_request: Request) -> HTMLResponse:
        return HTMLResponse(SETUP_HTML, headers=SETUP_HEADERS)

    async def auth_start(request: Request) -> HTMLResponse | RedirectResponse:
        async with request.form(**AUTH_FORM_LIMITS) as form:
            submitted_secret = form.get("secret")
        if not isinstance(submitted_secret, str) or not secrets.compare_digest(
            submitted_secret.encode(), mcp_secret.encode()
        ):
            log.logger.info("sign-in: wrong connector secret entered at /auth")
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
        response = RedirectResponse(
            whoop.authorize_url(redirect_uri, state),
            status_code=303,
            headers=SETUP_HEADERS,
        )
        response.set_cookie(
            state_cookie,
            state,
            max_age=OAUTH_STATE_TTL,
            path="/",
            secure=secure_cookie,
            httponly=True,
            samesite="lax",
        )
        log.logger.info("sign-in: connector secret accepted, sending the browser to WHOOP")
        return response

    async def auth_callback(request: Request) -> HTMLResponse:
        code = request.query_params.get("code")
        state = request.query_params.get("state", "")
        expires_at = oauth_states.pop(state, 0)
        same_browser = bool(state) and secrets.compare_digest(
            request.cookies.get(state_cookie, "").encode(), state.encode()
        )

        def page(content: str, status_code: int = 200) -> HTMLResponse:
            response = HTMLResponse(content, status_code=status_code, headers=SETUP_HEADERS)
            if same_browser:
                # This callback used up the browser's state, so its cookie has done its job.
                # A stray or forged callback leaves the cookie alone: it must not cancel a
                # sign-in that is still running in this browser.
                response.delete_cookie(
                    state_cookie, path="/", secure=secure_cookie, httponly=True, samesite="lax"
                )
            return response

        if not code or not same_browser or expires_at <= datetime.now(timezone.utc).timestamp():
            log.logger.info(
                "sign-in: callback refused: %s",
                f"WHOOP sent no code (OAuth error {request.query_params.get('error')!r:.60})"
                if not code
                else "state cookie missing or different: use the browser that entered the secret"
                if not same_browser
                else "state unknown or expired: over 10 minutes passed, or the server restarted",
            )
            return page(
                "<h1>Authorization expired or was declined.</h1>"
                "<p><a href='/auth'>Try again</a> in the browser where you enter the "
                "connector secret.</p>",
                status_code=400,
            )
        try:
            await whoop.exchange_code(code, redirect_uri)
        except WhoopAuthError as exc:
            # Also covers a token endpoint that timed out or could not be reached.
            log.logger.info("sign-in: code exchange failed: %s", exc)
            return page(
                "<h1>WHOOP authorization failed.</h1><p>Check the app credentials and callback URL.</p>",
                status_code=400,
            )
        log.logger.info("sign-in: connected, WHOOP tokens saved")
        return page(
            "<h1>Connected.</h1><p>WHOOP is now linked to this MCP server. "
            "You can close this tab and return to your MCP client.</p>"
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
            Mount(f"/{mcp_secret}", app=_without_origin(mcp_app)),
        ],
        lifespan=lifespan,
    )


def _check_token_store(path: Path) -> None:
    """Exit now, not at the first sign-in, if WHOOP tokens can't be saved at `path`.

    A failed save turns the sign-in callback into a server error, or keeps a refreshed token
    only in memory: WHOOP has already retired the saved one, so the next restart loses access.
    """
    try:
        if path.is_dir():
            raise IsADirectoryError(f"{path} is a folder")
        probe = path.with_name(f".{path.name}.write-check")
        write_private_json(probe, {})  # the same steps as a token save
        probe.unlink(missing_ok=True)  # another instance starting may have removed it
    except OSError as exc:
        raise SystemExit(
            f"TOKEN_STORE_PATH={path}: WHOOP tokens can't be saved there ({exc}). "
            "Set it to a file in a folder this server can write, such as a mounted volume."
        ) from None


def app_from_env() -> Starlette:
    """Build the hosted app from environment variables, or exit with a clear message."""
    import os

    from dotenv import load_dotenv

    load_dotenv()

    def setting(name: str) -> str:
        # A value pasted into an env file or a secret store can pick up spaces or a trailing
        # newline. In MCP_SECRET either would end up in the connector path and the /auth check.
        return os.environ.get(name, "").strip()

    client_id = setting("WHOOP_CLIENT_ID")
    client_secret = setting("WHOOP_CLIENT_SECRET")
    public_url = setting("PUBLIC_URL").rstrip("/")
    mcp_secret = setting("MCP_SECRET")

    if not client_id or not client_secret:
        raise SystemExit("WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET are required.")
    if not public_url:
        raise SystemExit("PUBLIC_URL is required (your deployed https URL, no trailing slash).")
    address = urlsplit(public_url)
    if address.scheme not in ("https", "http") or not address.netloc:
        # Without the scheme, WHOOP would get a redirect URL that matches no registered one.
        raise SystemExit(
            f"PUBLIC_URL must be a full address starting with https://, got {public_url!r}."
        )
    if not mcp_secret or len(mcp_secret) < 24 or "{" in mcp_secret or "}" in mcp_secret:
        raise SystemExit(
            "MCP_SECRET must be set to a long random string (>=24 chars, no { or }). "
            'Generate with: python -c "import secrets; print(secrets.token_urlsafe(32))"'
        )
    if len(set(mcp_secret)) < MIN_SECRET_CHARACTERS:
        raise SystemExit(
            f"MCP_SECRET uses fewer than {MIN_SECRET_CHARACTERS} different characters, which a "
            "generated secret practically never does. Generate one with: "
            'python -c "import secrets; print(secrets.token_urlsafe(32))"'
        )
    extra_hosts = [host.strip().lower() for host in setting("EXTRA_ALLOWED_HOSTS").split(",")]
    extra_hosts = [host for host in extra_hosts if host]
    for host in extra_hosts:
        if not HOST_ENTRY.fullmatch(host):
            raise SystemExit(
                "EXTRA_ALLOWED_HOSTS takes host names separated by commas, such as "
                f"whoop.internal or whoop.internal:8080, without https:// or a path; got {host!r}."
            )
    token_store_path = os.environ.get("TOKEN_STORE_PATH", "./tokens.json")
    _check_token_store(Path(token_store_path))
    return build_app(
        client_id=client_id,
        client_secret=client_secret,
        public_url=public_url,
        mcp_secret=mcp_secret,
        token_store_path=token_store_path,
        bootstrap_refresh_token=setting("WHOOP_REFRESH_TOKEN") or None,
        extra_hosts=extra_hosts,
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
