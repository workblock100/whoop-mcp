"""Command line entry point: `whoop-mcp`.

    whoop-mcp auth      one-time WHOOP sign-in (opens your browser)
    whoop-mcp           run the MCP server over stdio (what MCP clients launch)
    whoop-mcp demo      run the same server on built-in sample data (no WHOOP account)
    whoop-mcp doctor    check credentials, tokens and one live API call
    whoop-mcp config    print setup snippets for Codex, Claude and Cursor
    whoop-mcp logout    delete stored tokens (add --all to delete credentials too)
    whoop-mcp hosted    run the hosted HTTP server (see README, hosted mode)

Everything except `serve` and `demo` writes to stderr, and those two write only
MCP messages to stdout, as the stdio transport requires.
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import secrets
import sys
import webbrowser
from typing import TYPE_CHECKING

from . import __version__
from .config import (
    config_dir,
    credentials_path,
    load_credentials,
    redirect_uri,
    save_credentials,
    token_path,
)

if TYPE_CHECKING:
    from .client import WhoopClient

REPO_SPEC = "git+https://github.com/workblock100/whoop-mcp"
LOCAL_HINT = "Run `whoop-mcp auth` in a terminal to connect WHOOP."


def _say(message: str = "") -> None:
    print(message, file=sys.stderr)


def _client(client_id: str, client_secret: str) -> WhoopClient:
    from .client import TokenStore, WhoopClient

    return WhoopClient(
        client_id=client_id,
        client_secret=client_secret,
        token_store=TokenStore(token_path()),
        auth_hint=LOCAL_HINT,
    )


def cmd_serve(_args: argparse.Namespace) -> int:
    from mcp.server.fastmcp import FastMCP

    from .tools import INSTRUCTIONS, register_tools

    creds = load_credentials()
    if creds is None:
        _say(f"whoop-mcp: no WHOOP credentials found. {LOCAL_HINT}")
        creds = ("", "")
    mcp = FastMCP("whoop", instructions=INSTRUCTIONS)
    register_tools(mcp, _client(*creds))
    mcp.run(transport="stdio")
    return 0


def cmd_demo(_args: argparse.Namespace) -> int:
    from .demo import run_demo

    run_demo()
    return 0


def cmd_auth(args: argparse.Namespace) -> int:
    from .local_auth import CallbackError, wait_for_callback

    creds = None if args.reset else load_credentials()
    if creds is None:
        _say("Paste the Client ID and Client Secret from your app at https://developer.whoop.com")
        client_id = os.environ.get("WHOOP_CLIENT_ID") or input("WHOOP Client ID: ").strip()
        client_secret = os.environ.get("WHOOP_CLIENT_SECRET") or getpass.getpass(
            "WHOOP Client Secret (hidden): "
        ).strip()
        if not client_id or not client_secret:
            _say("Both values are required.")
            return 2
        path = save_credentials(client_id, client_secret)
        _say(f"Saved credentials to {path} (readable only by you).")
        creds = (client_id, client_secret)

    redirect = args.redirect_uri or redirect_uri()
    client = _client(*creds)
    state = secrets.token_urlsafe(16)
    url = client.authorize_url(redirect, state)

    _say(f"Your WHOOP app's Redirect URL must be exactly: {redirect}")
    _say("Open this link to approve read-only access:")
    _say(url)
    if not args.no_browser:
        webbrowser.open(url)
    _say("Waiting for WHOOP (5 minutes)...")

    try:
        code = wait_for_callback(redirect, state, timeout=args.timeout)
    except CallbackError as exc:
        _say(f"Not connected: {exc}")
        return 1

    async def exchange() -> None:
        try:
            await client.exchange_code(code, redirect)
        finally:
            await client.aclose()

    from .client import WhoopAuthError

    try:
        asyncio.run(exchange())
    except WhoopAuthError as exc:
        _say(f"Not connected: {exc}")
        return 1
    _say(f"Connected. Tokens saved to {token_path()} (readable only by you).")
    _say("Next: run `whoop-mcp config` to add it to Codex, Claude or Cursor.")
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    _say(f"whoop-mcp {__version__}")
    _say(f"Config folder: {config_dir()}")
    creds = load_credentials()
    _say(f"Credentials:   {'found' if creds else 'missing (run whoop-mcp auth)'}")
    tokens = token_path()
    _say(f"Tokens:        {'found' if tokens.exists() else 'missing (run whoop-mcp auth)'}")
    if not creds or not tokens.exists():
        return 1

    from .client import WhoopAuthError

    client = _client(*creds)

    async def probe() -> dict:
        try:
            return await client.request("/developer/v2/user/measurement/body")
        finally:
            await client.aclose()

    try:
        asyncio.run(probe())
    except WhoopAuthError as exc:
        _say(f"WHOOP API:     failed ({exc})")
        return 1
    _say("WHOOP API:     OK, read-only access works")
    return 0


def cmd_config(_args: argparse.Namespace) -> int:
    snippet = f'"command": "uvx", "args": ["--from", "{REPO_SPEC}", "whoop-mcp"]'
    print(
        f"""Codex CLI (one command):
  codex mcp add whoop -- uvx --from {REPO_SPEC} whoop-mcp

Codex (~/.codex/config.toml):
  [mcp_servers.whoop]
  command = "uvx"
  args = ["--from", "{REPO_SPEC}", "whoop-mcp"]

Claude Code (one command):
  claude mcp add whoop -- uvx --from {REPO_SPEC} whoop-mcp

Claude Desktop (claude_desktop_config.json) and Cursor (~/.cursor/mcp.json):
  {{"mcpServers": {{"whoop": {{{snippet}}}}}}}
"""
    )
    return 0


def cmd_logout(args: argparse.Namespace) -> int:
    removed = []
    for path in [token_path()] + ([credentials_path()] if args.all else []):
        if path.exists():
            path.unlink()
            removed.append(str(path))
    _say("Removed: " + ", ".join(removed) if removed else "Nothing to remove.")
    return 0


def cmd_hosted(_args: argparse.Namespace) -> int:
    from .hosted import run_hosted

    run_hosted()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="whoop-mcp",
        description="Read-only MCP server for your WHOOP data.",
    )
    parser.add_argument("--version", action="version", version=f"whoop-mcp {__version__}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("serve", help="run the MCP server over stdio (the default)")
    sub.add_parser(
        "demo",
        help="run the MCP server over stdio on built-in sample data (no WHOOP account needed)",
    )

    auth = sub.add_parser("auth", help="connect your WHOOP account (one time)")
    auth.add_argument("--redirect-uri", help="override the localhost redirect URL")
    auth.add_argument("--no-browser", action="store_true", help="print the link instead")
    auth.add_argument("--reset", action="store_true", help="ask for new app credentials")
    auth.add_argument("--timeout", type=float, default=300, help=argparse.SUPPRESS)

    sub.add_parser("doctor", help="check that everything is connected")
    sub.add_parser("config", help="print setup snippets for MCP clients")

    logout = sub.add_parser("logout", help="delete stored WHOOP tokens")
    logout.add_argument("--all", action="store_true", help="also delete saved credentials")

    sub.add_parser("hosted", help="run the hosted HTTP server (env vars, see README)")
    return parser


COMMANDS = {
    None: cmd_serve,
    "serve": cmd_serve,
    "demo": cmd_demo,
    "auth": cmd_auth,
    "doctor": cmd_doctor,
    "config": cmd_config,
    "logout": cmd_logout,
    "hosted": cmd_hosted,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
