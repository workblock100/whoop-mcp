"""Opt-in diagnostic logs on stderr, with secrets scrubbed from every record.

WHOOP_MCP_LOG=info logs each tool call, token refresh and hosted sign-in step;
WHOOP_MCP_LOG=debug also logs every WHOOP request and each page a tool reads. Unset or `off`,
the default, logs nothing. Logs go to stderr only: in stdio mode stdout carries MCP messages.

Every record passes through RedactSecrets before it is written. It blanks out the values
handed to register_secret (the WHOOP client secret, tokens, authorization codes, the hosted
connector secret) and anything shaped like a credential: the word after "Bearer", and the value
after a name such as access_token, client_secret, code or Authorization.
"""
from __future__ import annotations

import functools
import inspect
import logging
import os
import re
import sys
import time
from collections import deque
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

ENV_VAR = "WHOOP_MCP_LOG"
LEVELS = {"debug": logging.DEBUG, "info": logging.INFO}
FORMAT = "%(asctime)s whoop-mcp %(levelname)s %(message)s"
REDACTED = "[redacted]"

# Shorter values aren't hidden: real secrets are longer, and short ones would blank out words.
MIN_SECRET_LENGTH = 8
# Tokens and codes are replaced as WHOOP rotates them; the newest this many are kept.
MAX_ROTATING = 32

# The value after a credential's name: `name=value`, `name: value`, `"name": "value"`.
# The scheme is possessive (?+), so `Authorization: Bearer [redacted]` is left as it is.
_NAMED = re.compile(
    r"""(?ix)
    (?P<name>\b(?:access_token|refresh_token|id_token|client_secret|mcp_secret|secret|
                 password|token|code|state|authorization)\b)
    (?P<sep>["']?\s*[:=]\s*["']?)
    (?:(?:bearer|basic)\s+)?+[^\s"'&,;()\[\]{}<>]+
    """
)
_BEARER = re.compile(r"(?i)\b(?P<scheme>bearer)\s+[^\s\"',;()\[\]{}<>]+")

_lasting: set[str] = set()
_rotating: deque[str] = deque(maxlen=MAX_ROTATING)
_handler: logging.Handler | None = None

logger = logging.getLogger("whoop_mcp")
# Silent until configure() turns logs on. Without this, a handler another library puts on the
# root logger (FastMCP adds one at INFO) would print these records.
logger.propagate = False
logger.setLevel(logging.CRITICAL + 1)


def register_secret(*values: str | None, rotating: bool = False) -> None:
    """Hide these values, and their URL-encoded forms, from every log record from now on.

    rotating=True is for tokens and authorization codes: only the newest MAX_ROTATING of them
    are kept, so a server that runs for months doesn't collect every token it ever had.
    """
    for value in values:
        if not isinstance(value, str) or len(value) < MIN_SECRET_LENGTH:
            continue
        for form in {value, quote(value, safe="")}:
            if not rotating:
                _lasting.add(form)
            elif form not in _rotating:
                _rotating.append(form)


def register_tokens(tokens: Mapping[str, Any]) -> None:
    """Hide the access and refresh tokens in `tokens` (a token reply or the token file)."""
    register_secret(tokens.get("access_token"), tokens.get("refresh_token"), rotating=True)


def redact(text: str) -> str:
    """`text` with every registered secret and anything shaped like a credential blanked out."""
    for value in sorted({*_lasting, *_rotating}, key=len, reverse=True):
        text = text.replace(value, REDACTED)
    text = _NAMED.sub(rf"\g<name>\g<sep>{REDACTED}", text)
    return _BEARER.sub(rf"\g<scheme> {REDACTED}", text)


class RedactSecrets(logging.Filter):
    """Rewrites each record so its message, traceback and stack hold no secret."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # arguments that don't fit the format: still log, never raise here
            message = f"{record.msg} {record.args}"
        record.msg, record.args = redact(message), None
        if record.exc_info:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.exc_info = None
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


_REDACT = RedactSecrets()
# On the logger, so any handler attached to it gets clean records; on the handler as well (in
# configure), which also covers records from child loggers that propagate to it.
logger.addFilter(_REDACT)


def configure() -> None:
    """Apply WHOOP_MCP_LOG: write this package's logs to the current stderr, or nothing."""
    global _handler
    if _handler is not None:
        logger.removeHandler(_handler)
        _handler = None
    setting = os.environ.get(ENV_VAR, "")
    level = LEVELS.get(setting.strip().lower())
    if level is None:
        logger.setLevel(logging.CRITICAL + 1)
        if setting.strip().lower() not in ("", "off"):
            print(f"whoop-mcp: {ENV_VAR}={setting!r} is not debug, info or off, so logs are off.",
                  file=sys.stderr)
        return
    _handler = logging.StreamHandler(sys.stderr)
    _handler.setFormatter(logging.Formatter(FORMAT))
    _handler.addFilter(_REDACT)
    logger.addHandler(_handler)
    logger.setLevel(level)


def since(started: float) -> str:
    """Time since `started`, a time.perf_counter() reading, for a log line."""
    return f"{(time.perf_counter() - started) * 1000:.0f} ms"


def trace_tool_calls(mcp: FastMCP) -> None:
    """Apply WHOOP_MCP_LOG and, if logs are on, log each call of the tools `mcp` registers next.

    Each call logs the tool's name, its arguments, whether it worked and how long it took.
    With logs off, `mcp` is left exactly as it was.
    """
    configure()
    if not logger.isEnabledFor(logging.INFO):
        return
    register = mcp.tool

    def tool(*args: Any, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        decorate = register(*args, **kwargs)
        return lambda fn: decorate(_traced(fn))

    setattr(mcp, "tool", tool)  # an instance attribute, so it stands in for FastMCP.tool


def _traced(fn: Callable[..., Any]) -> Callable[..., Any]:
    """`fn`, logging each call. functools.wraps keeps the name, docstring and signature that
    FastMCP reads to build the tool's schema, and FastMCP passes every argument by name."""

    @functools.wraps(fn)
    async def call(**kwargs: Any) -> Any:
        shown = ", ".join(f"{name}={value!r}" for name, value in kwargs.items())
        logger.debug("tool %s(%s) started", fn.__name__, shown)
        started = time.perf_counter()
        try:
            result = fn(**kwargs)
            if inspect.isawaitable(result):
                result = await result
        except BaseException as exc:  # cancellation included, then raised again unchanged
            logger.info("tool %s(%s) failed after %s: %s: %s",
                        fn.__name__, shown, since(started), type(exc).__name__, exc)
            raise
        logger.info("tool %s(%s) ok in %s", fn.__name__, shown, since(started))
        return result

    return call
