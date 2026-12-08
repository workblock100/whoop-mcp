"""One-time WHOOP sign-in for local mode.

Catches WHOOP's redirect on a short-lived localhost listener. The caller opens WHOOP's
consent page in your browser once that listener is up, and exchanges the code for tokens
with WhoopClient; this module is standard library only.
"""
from __future__ import annotations

import html
import secrets
import socket
import socketserver
import sys
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

DONE_PAGE = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<title>WHOOP MCP</title>
<body style="font:16px/1.5 system-ui,sans-serif;max-width:520px;margin:48px auto;padding:0 16px">
<h1>{title}</h1><p>{body}</p></body>"""

# OAuth error codes are short printable ASCII (RFC 6749, section 4.1.2.1).
MAX_ERROR_CODE = 64


class CallbackError(Exception):
    pass


class _CallbackServer(HTTPServer):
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


def _listen_address(redirect_uri: str) -> tuple[str, int, str]:
    parts = urlsplit(redirect_uri)
    if parts.scheme != "http" or parts.hostname not in ("localhost", "127.0.0.1"):
        raise CallbackError(
            "Local sign-in needs a redirect URI like http://localhost:8765/callback "
            f"(got {redirect_uri!r})."
        )
    return "127.0.0.1", parts.port or 80, parts.path or "/"


def _error_code(value: str) -> str:
    """WHOOP's `error` value, cut to printable ASCII so it can't inject terminal escapes."""
    return "".join(ch for ch in value if " " <= ch <= "~")[:MAX_ERROR_CODE]


def wait_for_callback(
    redirect_uri: str,
    expected_state: str,
    timeout: float = 300,
    on_listening: Callable[[], None] | None = None,
) -> str:
    """Serve the redirect URI on localhost until WHOOP calls back. Returns the auth code.

    `on_listening` runs once the listener accepts connections and before the wait starts:
    open the browser there, so WHOOP's redirect can't reach the port before it is open, and
    a port that is already taken fails before anyone is sent to WHOOP.

    Only the first request that carries this sign-in's `state` ends the wait. Requests with
    a missing or different state (a stale tab, another program, a web page probing
    localhost) get an error page and are otherwise ignored, so they can't cut the sign-in
    short, and nothing that arrives after the real reply can change its result.
    """
    host, port, path = _listen_address(redirect_uri)
    expected = expected_state.encode()
    result: dict[str, str] = {}
    ignored = 0
    done = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (http.server naming)
            nonlocal ignored
            parts = urlsplit(self.path)
            if parts.path != path:
                self.send_error(404)
                return
            if done.is_set():
                self._page(409, "Already handled", "This sign-in has finished. Check your terminal.")
                return
            query = parse_qs(parts.query)
            state = (query.get("state") or [""])[0]
            if not secrets.compare_digest(state.encode(), expected):
                ignored += 1
                self._page(
                    400,
                    "Not connected",
                    "This reply does not belong to the sign-in that is running. "
                    "Open the link printed in your terminal.",
                )
                return
            code = (query.get("code") or [""])[0]
            error = _error_code((query.get("error") or [""])[0])
            if error or not code:
                result["error"] = f"WHOOP did not grant access ({error or 'no code returned'})."
            else:
                result["code"] = code
            # Record the outcome before writing the page, so a closed tab can't lose it.
            done.set()
            if "code" in result:
                self._page(
                    200,
                    "Connected",
                    "WHOOP is linked. You can close this tab and go back to your terminal.",
                )
            else:
                self._page(400, "Not connected", result["error"])

        def _page(self, status: int, title: str, body: str) -> None:
            page = DONE_PAGE.format(title=html.escape(title), body=html.escape(body)).encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *_args: object) -> None:  # keep the terminal quiet
            return

    try:
        server = _CallbackServer((host, port), Handler)
    except OSError as exc:
        raise CallbackError(
            f"Could not listen on port {port}: {exc.strerror or exc}. If another program uses "
            "that port, close it, or pass --redirect-uri with another port and set the same "
            "Redirect URL in your WHOOP app."
        ) from exc
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        if on_listening is not None:
            on_listening()
        if not done.wait(timeout):
            hint = (
                f" Ignored {ignored} request(s) that did not match this sign-in."
                if ignored
                else ""
            )
            raise CallbackError(f"Timed out waiting for WHOOP.{hint} Run auth again.")
    finally:
        server.shutdown()
        server.server_close()
    if "error" in result:
        raise CallbackError(result["error"])
    return result["code"]
