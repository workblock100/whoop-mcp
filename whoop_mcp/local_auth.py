"""One-time WHOOP sign-in for local mode.

Opens WHOOP's consent page in your browser and catches the redirect on a
short-lived localhost listener. Standard library only, apart from the token
exchange, which the caller does with WhoopClient.
"""
from __future__ import annotations

import html
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

DONE_PAGE = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<title>WHOOP MCP</title>
<body style="font:16px/1.5 system-ui,sans-serif;max-width:520px;margin:48px auto;padding:0 16px">
<h1>{title}</h1><p>{body}</p></body>"""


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


def wait_for_callback(redirect_uri: str, expected_state: str, timeout: float = 300) -> str:
    """Serve the redirect URI on localhost until WHOOP calls back. Returns the auth code."""
    host, port, path = _listen_address(redirect_uri)
    result: dict[str, str] = {}
    done = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (http.server naming)
            parts = urlsplit(self.path)
            if parts.path != path:
                self.send_error(404)
                return
            query = parse_qs(parts.query)
            state = (query.get("state") or [""])[0]
            code = (query.get("code") or [""])[0]
            error = (query.get("error") or [""])[0]
            if state != expected_state:
                result["error"] = "The sign-in reply did not match this request. Run auth again."
            elif error or not code:
                result["error"] = f"WHOOP did not grant access ({error or 'no code returned'})."
            else:
                result["code"] = code
            ok = "code" in result
            page = DONE_PAGE.format(
                title="Connected" if ok else "Not connected",
                body=(
                    "WHOOP is linked. You can close this tab and go back to your terminal."
                    if ok
                    else html.escape(result["error"])
                ),
            )
            body = page.encode()
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done.set()

        def log_message(self, *_args: object) -> None:  # keep the terminal quiet
            return

    server = HTTPServer((host, port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        if not done.wait(timeout):
            raise CallbackError("Timed out waiting for WHOOP. Run auth again.")
    finally:
        server.shutdown()
        server.server_close()
    if "error" in result:
        raise CallbackError(result["error"])
    return result["code"]
