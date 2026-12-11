"""One-time WHOOP sign-in for local mode.

Catches WHOOP's redirect on a short-lived localhost listener. The caller opens WHOOP's
consent page in your browser once that listener is up, and exchanges the code for tokens
with WhoopClient; this module is standard library only. It also words each way the sign-in
can fail: what went wrong, in plain words, and the fix.
"""
from __future__ import annotations

import errno
import html
import os
import re
import secrets
import socket
import socketserver
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

DONE_PAGE = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<title>WHOOP MCP</title>
<body style="font:16px/1.5 system-ui,sans-serif;max-width:520px;margin:48px auto;padding:0 16px">
<h1>{title}</h1><p>{body}</p></body>"""

# OAuth error codes are short printable ASCII (RFC 6749, section 4.1.2.1).
MAX_ERROR_CODE = 64
# Longest part of WHOOP's `error_description` shown with an error code this module doesn't know.
MAX_ERROR_DESCRIPTION = 200

DASHBOARD = "https://developer-dashboard.whoop.com"
SCOPE_FIX = (
    f"In your app at {DASHBOARD}, tick all six read scopes (profile, body measurement, cycles, "
    "recovery, sleep, workout), save it, then run `whoop-mcp auth` again."
)
NO_REFRESH_TOKEN = (
    "WHOOP issued no refresh token, so access stops when this sign-in expires, within about an "
    "hour. If your app's scope list offers offline, tick it, then run `whoop-mcp auth` again."
)

# Errors that mean this machine has no IPv6 loopback, so no program can listen on [::1] either.
_NO_IPV6 = {errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL, errno.EPROTONOSUPPORT}


class CallbackError(Exception):
    pass


class _CallbackServer(ThreadingHTTPServer):
    # Each connection gets its own thread, so one that never sends a request can't hold up
    # WHOOP's redirect.
    #
    # HTTPServer sets SO_REUSEADDR. On Windows (not Linux or macOS) that lets another program
    # bind the same port while this listener waits, after which either one may get WHOOP's
    # redirect. Claim the port exclusively there instead.
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # Skip HTTPServer.server_bind, which also looks up a name for 127.0.0.1 with
        # socket.getfqdn. Nothing here uses it, and on macOS it can stall for half a minute
        # (35 s on GitHub's runners) before the listener is up.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.socket.getsockname()[1]


class _CallbackServer6(_CallbackServer):
    address_family = socket.AF_INET6


def _listen_address(redirect_uri: str) -> tuple[tuple[str, ...], int, str]:
    """(loopback addresses to listen on, port, path) for a local redirect URI.

    `localhost` takes both loopback addresses: browsers often try ::1 first, and a program
    listening there would otherwise get WHOOP's redirect instead of this sign-in.
    """
    parts = urlsplit(redirect_uri)
    if parts.scheme != "http" or parts.hostname not in ("localhost", "127.0.0.1"):
        raise CallbackError(
            "Local sign-in needs a redirect URI like http://localhost:8765/callback "
            f"(got {redirect_uri!r})."
        )
    hosts = ("127.0.0.1", "::1") if parts.hostname == "localhost" else ("127.0.0.1",)
    return hosts, parts.port or 80, parts.path or "/"


def _listen(host: str, port: int, handler: type[BaseHTTPRequestHandler]) -> _CallbackServer | None:
    """Listen on host:port, or return None for [::1] on a machine without IPv6 loopback."""
    server_class = _CallbackServer6 if ":" in host else _CallbackServer
    try:
        return server_class((host, port), handler)
    except OSError as exc:
        if server_class is _CallbackServer6 and exc.errno in _NO_IPV6:
            return None
        raise CallbackError(
            f"Could not listen on port {port}: {exc.strerror or exc}. Usually another program "
            "is using it, such as another `whoop-mcp auth` that is still waiting. Close that "
            "program, or pass --redirect-uri with another port and add that URL as a Redirect "
            "URL on your WHOOP app."
        ) from exc


def listener_problem(redirect_uri: str) -> str | None:
    """Why `whoop-mcp auth` couldn't listen for WHOOP's redirect right now, or None if it could.

    Opens and closes the same listeners the sign-in would, so `doctor` gives auth's own message.
    """
    servers: list[_CallbackServer] = []
    try:
        hosts, port, _ = _listen_address(redirect_uri)
        for host in hosts:
            server = _listen(host, port, BaseHTTPRequestHandler)
            if server is not None:
                servers.append(server)
    except CallbackError as exc:
        return str(exc)
    finally:
        for server in servers:
            server.server_close()
    return None


def _printable(value: str, limit: int) -> str:
    """`value` cut to printable ASCII, so text from a URL can't inject terminal escapes."""
    return "".join(ch for ch in value if " " <= ch <= "~")[:limit]


def _error_code(value: str) -> str:
    """WHOOP's `error` value, cut to printable ASCII so it can't inject terminal escapes."""
    return _printable(value, MAX_ERROR_CODE)


def credentials_step() -> str:
    """How to give `whoop-mcp auth` the Client ID and Secret again.

    auth takes them from WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET when those are set, even with
    --reset, so a wrong value there has to be corrected where it was set.
    """
    if os.environ.get("WHOOP_CLIENT_ID") or os.environ.get("WHOOP_CLIENT_SECRET"):
        return (
            "correct WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET where you set them (auth reads them "
            "from your environment), then run `whoop-mcp auth --reset`"
        )
    return "run `whoop-mcp auth --reset` and paste both again"


def callback_error(code: str, description: str = "") -> str:
    """What the `error` WHOOP sent back instead of a code means, and the fix.

    The codes are OAuth 2.0's (RFC 6749, section 4.1.2.1). A redirect URL or Client ID that
    doesn't match the app never gets here: that section forbids sending the browser back for
    those, so WHOOP shows its own error page and the wait ends as `_no_reply` describes.
    """
    if code == "access_denied":
        return (
            "You didn't approve access on WHOOP's page (access_denied). "
            "Run `whoop-mcp auth` again and approve."
        )
    if code == "invalid_scope":
        return (
            "Your WHOOP app doesn't allow all the data whoop-mcp reads (invalid_scope). "
            + SCOPE_FIX
        )
    if code in ("server_error", "temporarily_unavailable"):
        return (
            f"WHOOP had a problem on its side ({code}). "
            "Wait a few minutes, then run `whoop-mcp auth` again."
        )
    if not code:
        return "WHOOP sent your browser back without a sign-in code. Run `whoop-mcp auth` again."
    said = f": {description}" if description else ""
    return (
        f"WHOOP did not grant access ({code}{said}). Check the Client ID and the Redirect URL of "
        f"your app at {DASHBOARD}, then {credentials_step()}."
    )


def exchange_error(status: int | None, code: str | None, message: str) -> str:
    """What a failed code exchange means, and the fix.

    `status`, `code` and `message` are the WhoopAuthError's status, error and text: WHOOP's HTTP
    status (None when WHOOP couldn't be reached), its OAuth error code (RFC 6749, section 5.2)
    and the exchange's own description.
    """
    if status is None:
        return (
            f"{message} Check that this computer is online (and any proxy or firewall lets it "
            "reach api.prod.whoop.com), then run `whoop-mcp auth` again."
        )
    if code == "invalid_client" or (status == 401 and not code):
        return (
            f"WHOOP didn't accept your Client ID and Client Secret ({code or status}). Copy both "
            f"again from your app at {DASHBOARD}, then {credentials_step()}."
        )
    if code == "invalid_grant":
        return (
            "WHOOP didn't accept the sign-in code (invalid_grant): it expired or was already "
            "used. Run `whoop-mcp auth` again."
        )
    if status == 429 or status >= 500:
        return (
            f"WHOOP is busy or had a problem on its side ({status}). "
            "Wait a few minutes, then run `whoop-mcp auth` again."
        )
    return (
        f"{message.rstrip('.')}. Run `whoop-mcp auth` again; if it fails the same way, "
        f"{credentials_step()}."
    )


def redirect_line(redirect_uri: str) -> str:
    """The line that names the Redirect URL this sign-in uses."""
    return f"Your WHOOP app's Redirect URL must be exactly: {redirect_uri}"


def app_card(redirect_uri: str, read_scopes: list[str]) -> str:
    """What the WHOOP app needs, shown before `auth` asks for its Client ID and Secret.

    Someone who runs `auth` before creating an app learns here what to set on it. The card
    includes `redirect_line`, so `auth` doesn't print that line again after the prompts.
    """
    return "\n".join((
        f"No WHOOP app yet? Create one in the WHOOP Developer Dashboard: {DASHBOARD}",
        redirect_line(redirect_uri),
        f"Tick these scopes: {', '.join(read_scopes)}, plus offline if the list offers it, "
        "so you stay signed in.",
        "Then paste the app's Client ID and Client Secret.",
    ))


def missing_scopes_warning(missing: list[str]) -> str:
    """The warning for a sign-in that WHOOP granted without some of the read scopes."""
    granted = ", ".join(missing)
    return f"WHOOP didn't grant {granted}, so tools that read that data fail. {SCOPE_FIX}"


def browser_hint(redirect_uri: str) -> str:
    """What to do when no browser opened on this computer for the consent page."""
    port = _listen_address(redirect_uri)[1]
    if any(os.environ.get(name) for name in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY")):
        return (
            "No browser opened here, and you're connected over SSH: a browser on your own "
            "computer would send WHOOP's reply to its own localhost, not to this one. On your "
            f"computer, run `ssh -L {port}:localhost:{port} <this host>` in another terminal and "
            "keep it open, then open the link there."
        )
    return "No browser opened here: copy the link above into a browser on this computer."


def _no_reply(lead: str, redirect_uri: str, ignored: int) -> str:
    """Why WHOOP's reply never came, for a wait that timed out or was stopped."""
    if ignored:
        return (
            f"{lead}: {ignored} request(s) reached {redirect_uri} but did not match this sign-in, "
            "probably from an old WHOOP tab or an earlier `whoop-mcp auth`. Close old WHOOP "
            "tabs, then run `whoop-mcp auth` again and open only the link it prints."
        )
    return (
        f"{lead} before WHOOP sent your browser back to {redirect_uri}. If WHOOP showed an error "
        "page instead of asking you to approve, set a Redirect URL of exactly "
        f"{redirect_uri} on your app at {DASHBOARD}, then run `whoop-mcp auth` again. If that "
        f"URL is already there, the Client ID is wrong: {credentials_step()}."
    )


def wait_for_callback(
    redirect_uri: str,
    expected_state: str,
    timeout: float = 300,
    on_listening: Callable[[], None] | None = None,
) -> str:
    """Serve the redirect URI on localhost until WHOOP calls back. Returns the auth code.

    `on_listening` runs once the listener accepts connections and before the wait starts:
    open the browser there, so WHOOP's redirect can't reach the port before it is open, and
    a port that is already taken fails before anyone is sent to WHOOP. Ctrl+C during the wait
    ends it with a CallbackError that says what to check.

    Only the first request that carries this sign-in's `state` ends the wait. Requests with
    a missing or different state (a stale tab, another program, a web page probing
    localhost) get an error page and are otherwise ignored, so they can't cut the sign-in
    short, and nothing that arrives after the real reply can change its result.
    """
    hosts, port, path = _listen_address(redirect_uri)
    expected = expected_state.encode()
    result: dict[str, str] = {}
    ignored = 0
    done = threading.Event()
    lock = threading.Lock()  # requests run on their own threads, on one or two listeners

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (http.server naming)
            parts = urlsplit(self.path)
            if parts.path != path:
                self.send_error(404)
                return
            with lock:
                reply = self._take(parse_qs(parts.query))
            self._page(*reply)

        def _take(self, query: dict[str, list[str]]) -> tuple[int, str, str]:
            """Record this request's outcome if it is the reply, and return its page."""
            nonlocal ignored
            if done.is_set():
                return 409, "Already handled", "This sign-in has finished. Check your terminal."
            state = (query.get("state") or [""])[0]
            if not secrets.compare_digest(state.encode(), expected):
                ignored += 1
                return (
                    400,
                    "Not connected",
                    "This reply does not belong to the sign-in that is running. "
                    "Open the link printed in your terminal.",
                )
            code = (query.get("code") or [""])[0]
            error = _error_code((query.get("error") or [""])[0])
            if error or not code:
                description = (query.get("error_description") or [""])[0]
                result["error"] = callback_error(
                    error, _printable(description, MAX_ERROR_DESCRIPTION)
                )
            else:
                result["code"] = code
            # Record the outcome before writing the page, so a closed tab can't lose it.
            done.set()
            if "code" in result:
                return (
                    200,
                    "Connected",
                    "WHOOP is linked. You can close this tab and go back to your terminal.",
                )
            return 400, "Not connected", result["error"]

        def _page(self, status: int, title: str, body: str) -> None:
            # `command` in a message reads as code on the page too.
            body_html = re.sub(r"`([^`]+)`", r"<code>\1</code>", html.escape(body))
            page = DONE_PAGE.format(title=html.escape(title), body=body_html).encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *_args: object) -> None:  # keep the terminal quiet
            return

    servers: list[_CallbackServer] = []
    try:
        for host in hosts:
            server = _listen(host, port, Handler)
            if server is not None:
                servers.append(server)
    except CallbackError:
        for server in servers:
            server.server_close()
        raise
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        if on_listening is not None:
            on_listening()
        deadline = time.monotonic() + timeout
        try:
            # Short waits, so Ctrl+C stops the wait at once on Windows too.
            while not done.wait(min(0.25, max(0.0, deadline - time.monotonic()))):
                if time.monotonic() >= deadline:
                    raise CallbackError(_no_reply("Timed out", redirect_uri, ignored))
        except KeyboardInterrupt:
            if not done.is_set():
                raise CallbackError(_no_reply("Stopped", redirect_uri, ignored)) from None
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
    if "error" in result:
        raise CallbackError(result["error"])
    return result["code"]
