"""Hosted mode: a Streamable HTTP server for claude.ai web and mobile custom connectors.

Single-user deployment:
- The MCP endpoint requires MCP_SECRET in a URL path (default) or a Bearer header.
  Only one authentication method is active at a time.
- WHOOP tokens are stored server-side and rotated automatically.
- The instance owner starts WHOOP OAuth at /auth using the connector secret.
- The MCP endpoint answers only requests addressed to PUBLIC_URL's host (or another host the
  owner lists), so a web page that points its own domain at this server can't use it.
- Guessing the secret is slowed down: a client address that makes too many attempts at it gets
  429 for the rest of a 15-minute window.
- A request with an Origin header, which browsers add to what a web page sends, is answered only
  if that Origin is PUBLIC_URL's, https://claude.ai or one the owner lists, as the MCP spec's
  Streamable HTTP transport requires. MCP clients that aren't web pages send no Origin and pass.
"""
from __future__ import annotations

import contextlib
import ipaddress
import math
import re
import secrets
import time
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.types import ASGIApp, Receive, Scope, Send

from . import log
from ._sdk import Server, TransportSecuritySettings, http_app, server_kwargs
from .client import TokenStore, WhoopAuthError, WhoopClient
from .config import write_private_json
from .prompts import register_prompts
from .resources import register_resources
from .tools import INSTRUCTIONS, register_tools

OAUTH_STATE_TTL = 600
# app_from_env refuses a shorter MCP_SECRET, so a shorter first path segment can't be a guess.
MIN_SECRET_LENGTH = 24
# A placeholder typed by hand ("changeme" three times) passes the length check. Fewer than
# 8 different characters turn up in under 1 in 10**32 values of secrets.token_urlsafe(32)
# (43 characters) and about 1 in 10**19 of `openssl rand -hex 32` (64 characters).
MIN_SECRET_CHARACTERS = 8
# RFC 6750 section 2.1. In particular, a comma joining duplicate headers is invalid.
BEARER_TOKEN = re.compile(r"[A-Za-z0-9._~+/-]+=*")
# An EXTRA_ALLOWED_HOSTS entry: a host name or IP address as a Host header carries it, with
# an optional port.
HOST_ENTRY = re.compile(r"(?:[a-z0-9._-]+|\[[0-9a-f:.]+\])(?::[0-9]+)?")
# An EXTRA_ALLOWED_ORIGINS entry: an origin as a browser's Origin header carries it, a scheme
# and a host with an optional port.
ORIGIN_ENTRY = re.compile(r"https?://(?:[a-z0-9._-]+|\[[0-9a-f:.]+\])(?::[0-9]+)?")
DEFAULT_PORTS = {"http": 80, "https": 443}
STATE_COOKIE = "whoop_mcp_oauth_state"
# PUBLIC_URL may start with http:// only for these hosts, for local development. Anywhere else
# the connector secret and WHOOP's authorization code would cross the network unencrypted.
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
# Attempts at the connector secret (each POST /auth, and each request to a path that could be
# a connector URL but isn't) allowed from one client address in a window that starts at its
# first attempt. Past that the address gets 429 for the rest of the window, on every path but
# UNLIMITED_PATHS and the right connector URL included: otherwise a blocked guesser could still
# tell the right secret from wrong ones.
ATTEMPT_LIMIT = 20
ATTEMPT_WINDOW = 15 * 60  # seconds
# Addresses counted at once, so requests from many addresses can't use up memory. Past this,
# the address whose window ends first is forgotten.
MAX_TRACKED_ADDRESSES = 10_000
# Still answered for a blocked address: the platform's health checks, and the last step of a
# sign-in that has already passed the secret.
UNLIMITED_PATHS = ("/health", "/auth/callback")
# Answered whatever Origin a request carries: the platform's health checks, and the callback,
# a navigation from WHOOP's sign-in that the state cookie already ties to the owner's browser.
ORIGIN_UNCHECKED_PATHS = ("/health", "/auth/callback")
# Origins always allowed besides PUBLIC_URL's and EXTRA_ALLOWED_ORIGINS. Hosted mode is for
# claude.ai custom connectors, and developers of other MCP servers report that claude.ai sends
# this Origin. Allowing Anthropic's own origin doesn't weaken the DNS-rebinding protection,
# which is about pages on origins an attacker controls.
CLAUDE_ORIGINS = ("https://claude.ai",)
# The headers CLIENT_IP_HEADER can name: where a proxy in front of the server puts the
# client's address. Without one, attempts are counted per connection address.
CLIENT_IP_HEADERS = ("fly-client-ip", "cf-connecting-ip", "x-forwarded-for")
# The setup form sends one short field. Starlette's defaults accept up to 1000 fields of 1 MB
# each, held in memory, and file uploads of any size, all before the secret is checked.
AUTH_FORM_LIMITS = {"max_files": 0, "max_fields": 5, "max_part_size": 4096}
SETUP_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}
# The page with the sign-in form. Under no-referrer, browsers send its POST with "Origin: null"
# (Fetch standard, "append a request Origin header"), which the Origin check refuses;
# same-origin sends the page's own origin and still no Referer to other sites.
SETUP_PAGE_HEADERS = {**SETUP_HEADERS, "Referrer-Policy": "same-origin"}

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


def origin_of(url: str) -> str | None:
    """`url`'s origin as browsers write it in an Origin header: scheme://host, plus :port unless
    it is the scheme's default, in lower case. None unless `url` is an http or https address.

    A browser sends exactly that form. Anything after the host (a path, a trailing slash) is
    dropped, which only programs send, and a program could leave the header out anyway.
    """
    try:
        address = urlsplit(url.strip())
        port = address.port
    except ValueError:  # a port that isn't a number from 0 to 65535
        return None
    scheme, host = address.scheme.lower(), address.hostname
    if scheme not in DEFAULT_PORTS or not host:
        return None
    if ":" in host:  # an IPv6 address, which an origin puts in brackets
        host = f"[{host}]"
    return f"{scheme}://{host}" + ("" if port in (None, DEFAULT_PORTS[scheme]) else f":{port}")


def allowed_origins(public_url: str, extra_origins: Sequence[str] = ()) -> frozenset[str]:
    """The Origin header values the server accepts: PUBLIC_URL's origin and each extra one."""
    allowed: set[str] = set()
    for url in (public_url, *extra_origins):
        origin = origin_of(url)
        if origin is None:
            raise ValueError(f"Not an http or https origin: {url!r}")
        allowed.add(origin)
    return frozenset(allowed)


class AttemptLimiter:
    """Counts attempts at the connector secret per client address, in memory.

    An address's window starts at its first attempt and lasts `window` seconds. Once it has
    made `limit` attempts in it, `retry_after` gives the seconds left until the window ends.
    """

    def __init__(
        self,
        limit: int = ATTEMPT_LIMIT,
        window: float = ATTEMPT_WINDOW,
        max_addresses: int = MAX_TRACKED_ADDRESSES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit = limit
        self.window = window
        self.max_addresses = max_addresses
        self.clock = clock
        # address -> (window end, attempts). A new window is always added at the end, so the
        # first entry is the one that ends first.
        self.windows: dict[str, tuple[float, int]] = {}

    def retry_after(self, address: str) -> int:
        """Seconds until `address` may try again: 0 unless it has used up its attempts."""
        ends, attempts = self.windows.get(address, (0.0, 0))
        left = ends - self.clock()
        return math.ceil(left) if attempts >= self.limit and left > 0 else 0

    def record(self, address: str) -> None:
        """Count an attempt and warn once when the address reaches its limit."""
        now = self.clock()
        ends, attempts = self.windows.get(address, (0.0, 0))
        if ends <= now:
            self.windows.pop(address, None)
            while self.windows:
                first = next(iter(self.windows))
                if self.windows[first][0] > now and len(self.windows) < self.max_addresses:
                    break
                del self.windows[first]
            ends, attempts = now + self.window, 0
        self.windows[address] = (ends, attempts + 1)
        if attempts + 1 == self.limit:
            log.logger.warning(
                "limit: %d attempts at the connector secret from one address; it gets 429 for "
                "the rest of its %d-minute window",
                self.limit,
                math.ceil(self.window / 60),
            )


def _address_key(text: str) -> str | None:
    """`text` as the address attempts are counted against, or None if it isn't an IP address.

    An IPv6 address counts as its /64 network: one home or server usually has a whole /64, so
    counting single addresses would let one client try again from billions of them.
    """
    try:
        address = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ipaddress.IPv6Network((address, 64), strict=False))
    return str(address)


def client_address(scope: Scope, header: str | None = None) -> str:
    """The client address a request's attempts are counted against.

    `header` is where the proxy in front of the server puts the client's address. The last
    address in it is the one that proxy added: anything before it came from the client. If the
    header is missing or holds no IP address, the connection's own address is used.
    """
    if header:
        name = header.lower().encode("latin-1")
        values = [value for key, value in scope["headers"] if key == name]
        if values:
            address = _address_key(values[-1].decode("latin-1").rsplit(",", 1)[-1])
            if address:
                return address
    peer = scope.get("client")
    host = peer[0] if peer else ""
    return _address_key(host) or host


class _LimitAttempts:
    """Answers 429 to a client address that has used up its attempts at the connector secret."""

    def __init__(
        self, app: ASGIApp, path_secret: str | None, limiter: AttemptLimiter, header: str | None
    ) -> None:
        self.app = app
        self.secret = path_secret.encode() if path_secret else None
        self.limiter = limiter
        self.header = header

    def is_attempt(self, scope: Scope) -> bool:
        path: str = scope["path"]
        if path == "/auth":
            return scope["method"] == "POST"
        if self.secret is None:
            # The bearer endpoint counts rejected keys after the origin check.
            return False
        first = path[1:].split("/", 1)[0]
        return len(first) >= MIN_SECRET_LENGTH and not secrets.compare_digest(
            first.encode("utf-8", "replace"), self.secret
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in UNLIMITED_PATHS:
            await self.app(scope, receive, send)
            return
        address = client_address(scope, self.header)
        wait = self.limiter.retry_after(address)
        if wait:
            minutes = math.ceil(wait / 60)
            response = PlainTextResponse(
                "Too many attempts at the connector secret from your address. "
                f"Try again in {minutes} minute{'' if minutes == 1 else 's'}.",
                status_code=429,
                headers={**SETUP_HEADERS, "Retry-After": str(wait)},
            )
            await response(scope, receive, send)
            return
        # Counted before the request is handled, with no await in between, so requests sent all
        # at once can't each pass the check before any of them is counted.
        if self.is_attempt(scope):
            self.limiter.record(address)
        await self.app(scope, receive, send)


class _CheckOrigin:
    """Answers 403 to a request whose Origin header isn't one of the allowed origins.

    Browsers add Origin to what a web page sends, and the MCP spec's Streamable HTTP transport
    says a server MUST validate it, and answer 403 when it is present and invalid, to stop DNS
    rebinding. A request without one doesn't come from a web page and passes: MCP clients that
    run as programs, curl, and a browser opening a page by its address (a GET).
    """

    def __init__(self, app: ASGIApp, allowed: frozenset[str]) -> None:
        self.app = app
        self.allowed = allowed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in ORIGIN_UNCHECKED_PATHS:
            await self.app(scope, receive, send)
            return
        origins = [value.decode("latin-1") for name, value in scope["headers"] if name == b"origin"]
        refused = [origin for origin in origins if origin_of(origin) not in self.allowed]
        if refused:
            log.logger.warning(
                "origin: refused a request sent with Origin %.100r; if it is one of your own "
                "clients, add it to EXTRA_ALLOWED_ORIGINS",
                refused[0],
            )
            response = PlainTextResponse(
                "Invalid Origin header", status_code=403, headers=SETUP_HEADERS
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


class _BearerMCP:
    """Require a single connector key on each request, including existing MCP sessions."""

    def __init__(
        self, app: ASGIApp, secret: str, limiter: AttemptLimiter, header: str | None
    ) -> None:
        self.app = app
        self.secret = secret.encode("ascii")
        self.limiter = limiter
        self.header = header

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        values = [v for k, v in scope["headers"] if k == b"authorization"]
        if len(values) == 1:
            scheme, _, key = values[0].partition(b" ")
            if scheme.lower() == b"bearer" and secrets.compare_digest(key.lstrip(b" "), self.secret):
                # The SDK and WHOOP have no use for the connector key.
                headers = [(k, v) for k, v in scope["headers"] if k != b"authorization"]
                await self.app({**scope, "headers": headers}, receive, send)
                return
        if values:  # A client may first ask for a challenge without sending credentials.
            self.limiter.record(client_address(scope, self.header))
        response = PlainTextResponse(
            "A valid connector key is required.",
            status_code=401,
            headers={**SETUP_HEADERS, "WWW-Authenticate": 'Bearer realm="whoop-mcp"'},
        )
        await response(scope, receive, send)


def _without_origin(app: ASGIApp) -> ASGIApp:
    """Hide the Origin header from the MCP SDK's request check, leaving its Host check on.

    _CheckOrigin has already checked it, on every path. The SDK would refuse any Origin that
    isn't, letter for letter, in a list of its own; one check is easier to keep right than two.
    """

    async def handle(scope: Scope, receive: Receive, send: Send) -> None:
        headers = [(name, value) for name, value in scope["headers"] if name != b"origin"]
        await app({**scope, "headers": headers}, receive, send)

    return handle


def _check_auth_mode(mode: str, secret: str) -> None:
    if mode not in ("path", "bearer"):
        raise ValueError("MCP_AUTH_MODE must be path or bearer.")
    if mode == "bearer" and not BEARER_TOKEN.fullmatch(secret):
        raise ValueError("MCP_SECRET must be a valid bearer token. Generate it with secrets.token_urlsafe(32).")


def build_app(
    client_id: str,
    client_secret: str,
    public_url: str,
    mcp_secret: str,
    token_store_path: str,
    bootstrap_refresh_token: str | None = None,
    extra_hosts: Sequence[str] = (),
    client_ip_header: str | None = None,
    limiter: AttemptLimiter | None = None,
    extra_origins: Sequence[str] = (),
    auth_mode: str = "path",
) -> Starlette:
    _check_auth_mode(auth_mode, mcp_secret)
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
    # Checked on every path but ORIGIN_UNCHECKED_PATHS. A wrong Origin gets 403.
    origins = allowed_origins(public_url, [*CLAUDE_ORIGINS, *extra_origins])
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

    mcp = Server("whoop", **server_kwargs(INSTRUCTIONS, transport_security))
    register_tools(mcp, whoop)
    register_resources(mcp)
    register_prompts(mcp)
    log.logger.info("hosted: the redirect URL to register with WHOOP is %s", redirect_uri)
    log.logger.info(
        "hosted: requests sent with an Origin header are answered only for %s",
        ", ".join(sorted(origins)),
    )

    async def setup(_request: Request) -> HTMLResponse:
        return HTMLResponse(SETUP_HTML, headers=SETUP_PAGE_HEADERS)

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

    mcp_app = _without_origin(http_app(mcp, transport_security))
    attempts = limiter or AttemptLimiter()
    if auth_mode == "bearer":
        endpoint: Route | Mount = Route(
            "/mcp", _BearerMCP(mcp_app, mcp_secret, attempts, client_ip_header)
        )
    else:
        endpoint = Mount(f"/{mcp_secret}", app=mcp_app)

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        async with mcp.session_manager.run():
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
            endpoint,
        ],
        middleware=[
            Middleware(
                _LimitAttempts,
                path_secret=mcp_secret if auth_mode == "path" else None,
                limiter=attempts,
                header=client_ip_header,
            ),
            Middleware(_CheckOrigin, allowed=origins),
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
    auth_mode = os.environ.get("MCP_AUTH_MODE", "path").strip().lower()
    try:
        _check_auth_mode(auth_mode, mcp_secret)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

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
    if address.scheme == "http" and address.hostname not in LOCAL_HOSTS:
        raise SystemExit(
            f"PUBLIC_URL must start with https://, got {public_url!r}. Over http the connector "
            "secret and WHOOP's sign-in code would cross the network unencrypted; http:// is "
            "accepted only for localhost, 127.0.0.1 or [::1], for local development."
        )
    if (
        not mcp_secret
        or len(mcp_secret) < MIN_SECRET_LENGTH
        or "{" in mcp_secret
        or "}" in mcp_secret
    ):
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
    extra_origins = [
        origin.strip().lower().rstrip("/") for origin in setting("EXTRA_ALLOWED_ORIGINS").split(",")
    ]
    extra_origins = [origin for origin in extra_origins if origin]
    for origin in extra_origins:
        if not ORIGIN_ENTRY.fullmatch(origin) or origin_of(origin) is None:
            raise SystemExit(
                "EXTRA_ALLOWED_ORIGINS takes origins separated by commas, such as "
                "https://app.example.org or http://localhost:3000: http:// or https://, a host "
                f"and an optional port, without a path; got {origin!r}."
            )
    client_ip_header = setting("CLIENT_IP_HEADER")
    if client_ip_header and client_ip_header.lower() not in CLIENT_IP_HEADERS:
        raise SystemExit(
            "CLIENT_IP_HEADER takes Fly-Client-IP, CF-Connecting-IP or X-Forwarded-For, the "
            f"header your proxy puts the client's address in; got {client_ip_header!r}."
        )
    if not client_ip_header and setting("FLY_APP_NAME"):
        # Fly.io sets FLY_APP_NAME on its Machines, and its proxy sets Fly-Client-IP.
        client_ip_header = "Fly-Client-IP"
    log.logger.info(
        "hosted: attempts at the connector secret are counted per %s",
        f"address in {client_ip_header}" if client_ip_header else "connection address",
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
        client_ip_header=client_ip_header or None,
        extra_origins=extra_origins,
        auth_mode=auth_mode,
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
