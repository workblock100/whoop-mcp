"""Command line entry point: `whoop-mcp`.

    whoop-mcp auth      one-time WHOOP sign-in (opens your browser)
    whoop-mcp           run the MCP server over stdio (what MCP clients launch)
    whoop-mcp demo      run the same server on built-in sample data (no WHOOP account)
    whoop-mcp doctor    check credentials, tokens and one live API call
    whoop-mcp config    print setup snippets for Codex, Claude and Cursor
    whoop-mcp add X     add whoop-mcp to client X's config (claude-desktop, cursor, vscode),
                        or print the command that does (codex, claude-code)
    whoop-mcp logout    delete stored tokens (add --all to delete credentials too)
    whoop-mcp hosted    run the hosted HTTP server (see README, hosted mode)

`serve` and `demo` write only MCP messages to stdout, as the stdio transport requires.
`config` prints its snippets to stdout, as do `add`, `--help` and `--version`. Everything else
goes to stderr.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import getpass
import json
import os
import platform
import secrets
import sys
import time
import webbrowser
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from . import __version__
from .client_setup import CLIENTS, PACKAGE, add_client
from .config import (
    config_dir,
    credentials_path,
    ensure_private,
    ignored_settings,
    load_credentials,
    redirect_uri,
    save_credentials,
    saved_credentials,
    token_path,
)

try:  # POSIX: the refresh lock is an flock, as in client.py
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

if TYPE_CHECKING:
    from .client import WhoopClient

LOCAL_HINT = "Run `whoop-mcp auth` in a terminal to connect WHOOP."


def _say(message: str = "") -> None:
    print(message, file=sys.stderr)


def _interactive() -> bool:
    """Whether stdin is a terminal. MCP clients start the server with stdin on a pipe."""
    try:
        return sys.stdin is not None and sys.stdin.isatty()
    except (OSError, ValueError):  # closed or detached
        return False


def _client(client_id: str, client_secret: str) -> WhoopClient:
    from .client import TokenStore, WhoopClient

    return WhoopClient(
        client_id=client_id,
        client_secret=client_secret,
        token_store=TokenStore(token_path()),  # checks the file with ensure_private
        auth_hint=LOCAL_HINT,
    )


def cmd_serve(_args: argparse.Namespace) -> int:
    from ._sdk import Server, server_kwargs
    from .prompts import register_prompts
    from .resources import register_resources
    from .tools import INSTRUCTIONS, register_tools

    if _interactive():
        _say(
            "whoop-mcp: this is the MCP server, waiting for an MCP client on stdin (Ctrl+C stops "
            "it). You probably want `whoop-mcp --help`, `whoop-mcp auth`, `whoop-mcp add` or "
            "`whoop-mcp demo`."
        )
    creds = load_credentials()
    if creds is None:
        _say(f"whoop-mcp: no WHOOP credentials found. {LOCAL_HINT}")
        creds = ("", "")
    mcp = Server("whoop", **server_kwargs(INSTRUCTIONS))
    register_tools(mcp, _client(*creds))
    register_resources(mcp)
    register_prompts(mcp)
    mcp.run(transport="stdio")
    return 0


def cmd_demo(_args: argparse.Namespace) -> int:
    from .demo import run_demo

    run_demo()
    return 0


def cmd_auth(args: argparse.Namespace) -> int:
    from .client import READ_SCOPES
    from .local_auth import (
        NO_REFRESH_TOKEN,
        CallbackError,
        app_card,
        browser_hint,
        exchange_error,
        missing_scopes_warning,
        redirect_line,
        wait_for_callback,
    )

    redirect = args.redirect_uri or redirect_uri()
    creds = None if args.reset else load_credentials()
    # Set as WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET but not saved: an MCP client that starts
    # whoop-mcp without those variables couldn't refresh the tokens this sign-in saves.
    unsaved = creds is not None and saved_credentials() != creds
    # About to ask for the app's values: first say what the app needs, as there may be no app
    # yet. Both values set in the environment mean an app exists and nothing is asked.
    asks = creds is None and not (
        os.environ.get("WHOOP_CLIENT_ID") and os.environ.get("WHOOP_CLIENT_SECRET")
    )
    if asks:
        _say(app_card(redirect, READ_SCOPES))
    if creds is None:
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

    client = _client(*creds)
    state = secrets.token_urlsafe(16)
    url = client.authorize_url(redirect, state)

    if not asks:  # the card named it already
        _say(redirect_line(redirect))

    def open_consent_page() -> None:
        # Runs once the listener is up, so WHOOP's redirect can't reach a closed port.
        _say("Open this link to approve read-only access:")
        _say(url)
        if args.no_browser or not webbrowser.open(url):
            _say(browser_hint(redirect))
        _say(
            "Waiting for WHOOP (5 minutes). If WHOOP shows an error page instead of asking you "
            "to approve, press Ctrl+C to see what to fix."
        )

    try:
        code = wait_for_callback(
            redirect, state, timeout=args.timeout, on_listening=open_consent_page
        )
    except CallbackError as exc:
        _say(f"Not connected: {exc}")
        return 1

    granted: dict = {}

    async def exchange() -> None:
        try:
            granted.update(await client.exchange_code(code, redirect))
        finally:
            await client.aclose()

    from .client import WhoopAuthError, missing_scopes

    try:
        asyncio.run(exchange())
    except WhoopAuthError as exc:
        _say(f"Not connected: {exchange_error(exc.status, exc.error, str(exc))}")
        return 1
    _say(f"Connected. Tokens saved to {token_path()} (readable only by you).")
    if unsaved:
        # Only now: these tokens belong to this app, so the saved credentials must match them.
        path = save_credentials(*creds)
        _say(
            f"Saved WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET to {path} (readable only by you), "
            "so whoop-mcp can refresh access when a client starts it without them."
        )
    missing = missing_scopes(granted.get("scope"))
    if missing:
        _say(f"Warning: {missing_scopes_warning(missing)}")
    if not granted.get("refresh_token"):
        _say(f"Warning: {NO_REFRESH_TOKEN}")
    _say(
        f"Next: add it to your MCP client with `uvx {PACKAGE} add CLIENT` "
        f"(`whoop-mcp add CLIENT` if you installed with pipx), where CLIENT is one of: "
        f"{', '.join(CLIENTS)}."
    )
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    as_json = getattr(args, "json", False)
    if not as_json:
        _say(f"whoop-mcp {__version__}")
    # Each of these says on stderr what it ignores, tightens or can't fix.
    folder = config_dir()
    tokens = token_path()
    tokens_file = ensure_private(tokens)
    credentials_file = ensure_private(credentials_path())
    creds = load_credentials()
    result: dict[str, object] = {
        "version": __version__,
        "python": platform.python_version(),
        "platform": sys.platform,
        "config_dir": str(folder),
        "ignored_settings": ignored_settings(),
        "credentials": "found" if creds else "missing",
        "credentials_file": credentials_file,
        "tokens": "found" if tokens.exists() else "missing",
        "tokens_file": tokens_file,
        "api": "skipped",
        "api_error": None,
        "signin_listener": None,  # checked only while there are no tokens
        "missing_scopes": [],
        "refresh_token": None,
    }

    def finish(status: int) -> int:
        if as_json:
            print(json.dumps(result, indent=2))
        return status

    if not as_json:
        _say(f"Config folder: {folder}")
        _say(f"Credentials:   {'found' if creds else 'missing (run whoop-mcp auth)'}")
        _say(f"Tokens:        {'found' if tokens.exists() else 'missing (run whoop-mcp auth)'}")
        if "unchecked" in (tokens_file, credentials_file):
            _say("Permissions:   not checked (Windows couldn't read a file's access list)")
    from .local_auth import NO_REFRESH_TOKEN, listener_problem, missing_scopes_warning

    if not tokens.exists():  # `whoop-mcp auth` comes next: check it can listen for WHOOP
        problem = listener_problem(redirect_uri())
        result["signin_listener"] = problem or "ok"
        if problem and not as_json:
            _say(f"Sign-in:       {problem}")
    if not creds or not tokens.exists():
        return finish(1)

    import httpx

    from .client import WhoopAuthError, missing_scopes

    client = _client(*creds)
    saved: dict = {}

    async def probe() -> dict:
        try:
            saved.update(await client.store.get())
            return await client.request("/developer/v2/user/measurement/body")
        finally:
            await client.aclose()

    try:
        asyncio.run(probe())
    except (WhoopAuthError, httpx.HTTPError) as exc:
        if isinstance(exc, WhoopAuthError):
            error = str(exc)
        else:  # name only the kind: an httpx error's text can hold the request's URL
            error = (
                f"could not reach WHOOP ({type(exc).__name__}). Check that this computer is "
                "online and that any proxy or firewall lets it reach api.prod.whoop.com"
            )
        result["api"] = "failed"
        result["api_error"] = error
        if not as_json:
            _say(f"WHOOP API:     failed ({error})")
    else:
        result["api"] = "ok"
        if not as_json:
            _say("WHOOP API:     OK, read-only access works")
    missing = missing_scopes(saved.get("scope"))
    no_refresh = not saved.get("refresh_token")
    result["missing_scopes"] = missing
    result["refresh_token"] = "missing" if no_refresh else "found"
    if not as_json:
        if missing:
            _say(f"Scopes:        {missing_scopes_warning(missing)}")
        if no_refresh and "expires_at" in saved:  # a sign-in that WHOOP answered without one
            _say(f"Refresh token: {NO_REFRESH_TOKEN}")
    healthy = result["api"] == "ok" and not missing and not no_refresh
    return finish(0 if healthy else 1)


def cmd_add(args: argparse.Namespace) -> int:
    return add_client(args.client, demo=args.demo, dry_run=args.dry_run)


def cmd_config(_args: argparse.Namespace) -> int:
    snippet = f'"command": "uvx", "args": ["{PACKAGE}"]'
    print(
        f"""Codex CLI (one command):
  codex mcp add whoop -- uvx {PACKAGE}

Codex (~/.codex/config.toml):
  [mcp_servers.whoop]
  command = "uvx"
  args = ["{PACKAGE}"]

Claude Code (one command):
  claude mcp add whoop -- uvx {PACKAGE}

Claude Desktop (claude_desktop_config.json) and Cursor (~/.cursor/mcp.json):
  {{"mcpServers": {{"whoop": {{{snippet}}}}}}}
"""
    )
    return 0


def _refresh_lock_path(tokens: Path) -> Path:
    """The lock file token refreshes hold (TokenStore.refresh_lock in client.py)."""
    return Path(f"{tokens}.lock")


def _try_refresh_lock(fd: int) -> bool:
    """Take the refresh lock on `fd` without waiting: False if another process holds it.

    Raises OSError when the file system can't lock files. POSIX uses this module's `fcntl`;
    Windows uses client.py's msvcrt.locking, so both sides lock the same byte.
    """
    if fcntl is None:
        from .client import _try_lock

        return _try_lock(fd)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


@contextlib.contextmanager
def _refresh_lock_free(lock: Path, timeout: float) -> Iterator[bool]:
    """Hold the refresh lock, if there is one, so no refresh writes new tokens meanwhile.

    Waits up to `timeout` seconds for a refresh in another whoop-mcp process to finish.
    Yields whether the lock file may be deleted: True once this process holds the lock, or
    when nothing can hold it; False when there is no lock file to open, or a refresh still
    held it at the end of the wait.
    """
    if fcntl is None and sys.platform != "win32":  # no file locks, so no refresh holds it
        yield lock.exists()
        return
    try:
        fd = os.open(lock, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
    except OSError:  # no lock file to take
        yield False
        return
    locked = False
    try:
        deadline = time.monotonic() + timeout
        waiting = False
        while True:
            try:
                locked = _try_refresh_lock(fd)
            except OSError:  # no file locks on this file system, so no refresh can hold it either
                free = True
                break
            if locked or time.monotonic() >= deadline:
                free = locked
                break
            if not waiting:
                _say("Waiting for another whoop-mcp process to finish refreshing tokens...")
                waiting = True
            time.sleep(0.05)
        yield free
    finally:
        if locked:
            from .client import _unlock

            _unlock(fd)
        os.close(fd)  # closing the descriptor releases the lock


def cmd_logout(args: argparse.Namespace) -> int:
    from .client import REFRESH_LOCK_TIMEOUT

    tokens = token_path()
    lock = _refresh_lock_path(tokens)
    removed = []
    with _refresh_lock_free(lock, REFRESH_LOCK_TIMEOUT) as lock_free:
        for path in [tokens] + ([credentials_path()] if args.all else []):
            if path.exists():
                path.unlink()
                removed.append(str(path))
        if lock_free and sys.platform != "win32":
            lock.unlink(missing_ok=True)
    if lock_free and sys.platform == "win32":
        # Windows deletes no file that is open, this process's own descriptor included, so the
        # lock file goes once it is released. A refresh that has opened it since keeps it.
        try:
            lock.unlink(missing_ok=True)
        except PermissionError:
            lock_free = False
    if lock_free:
        removed.append(str(lock))
    _say("Removed: " + ", ".join(removed) if removed else "Nothing to remove.")
    if not lock_free and lock.exists():
        _say(
            f"Left {lock} in place: another whoop-mcp process may still be refreshing. "
            "The file holds no tokens."
        )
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

    doctor = sub.add_parser("doctor", help="check that everything is connected")
    doctor.add_argument("--json", action="store_true", help="print the result as JSON on stdout")
    sub.add_parser("config", help="print setup snippets for MCP clients")

    add = sub.add_parser(
        "add",
        help="add whoop-mcp to an MCP client's config file, or print the command that does",
        description=(
            "Add whoop-mcp to Claude Desktop, Cursor or VS Code by editing its config file: only "
            "the whoop entry changes, and the old file is kept as a timestamped .bak next to it. "
            "For Codex and Claude Code, print their own one-line command instead."
        ),
    )
    add.add_argument("client", choices=CLIENTS)
    add.add_argument("--demo", action="store_true", help="add the demo server as whoop-demo")
    add.add_argument("--dry-run", action="store_true", help="print the change without writing it")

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
    "add": cmd_add,
    "logout": cmd_logout,
    "hosted": cmd_hosted,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
