"""One-time WHOOP sign-in for local mode.

Opens WHOOP's consent page in your browser and catches the redirect on a
short-lived localhost listener. Standard library only, apart from the token
exchange, which the caller does with WhoopClient.
"""
from __future__ import annotations

import html
import secrets
import threading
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


def wait_for_callback(redirect_uri: str, expected_state: str, timeout: float = 300) -> str:
    """Serve the redirect URI on localhost until WHOOP calls back. Returns the auth code.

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

        def log_message(self, *_args) -> None:  # keep the terminal quiet
            return

    server = HTTPServer((host, port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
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
