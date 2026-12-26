"""WHOOP API v2 client with OAuth refresh-token rotation.

WHOOP rotates refresh tokens on every refresh: each call to /oauth/oauth2/token
returns a NEW refresh_token that invalidates the old one (and the old access
token). The latest token is persisted to disk so restarts don't lose auth.

Several processes can share one token file (each MCP client starts its own
local server), so the file, not memory, is the source of truth: the store
re-reads it when it changes, and refreshes hold a lock on a sibling `.lock`
file (flock on POSIX, msvcrt.locking on Windows) so two processes never spend the
same refresh token.
"""
from __future__ import annotations

import asyncio
import contextlib
import errno
import json
import os
import random
import re
import sys
import time
from collections.abc import AsyncIterator, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from . import log
from .config import ensure_private, write_private_json

try:  # POSIX: refreshes lock the `.lock` file with flock
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

if sys.platform == "win32":  # Windows: refreshes lock its first byte with msvcrt.locking
    import msvcrt

WHOOP_API_BASE = "https://api.prod.whoop.com"
TOKEN_URL = f"{WHOOP_API_BASE}/oauth/oauth2/token"
AUTH_URL = f"{WHOOP_API_BASE}/oauth/oauth2/auth"

# A WHOOP API path: /-separated segments of RFC 3986 unreserved characters, so nothing in it
# reads as a host, query, fragment or percent-escape.
API_PATH = re.compile(r"(?:/[A-Za-z0-9._~-]+)+")

# WHOOP caps collection pages at 25 records.
MAX_PAGE_SIZE = 25

# Most WHOOP API requests in flight at once, from all tool calls together. WHOOP publishes
# limits of 100 requests a minute and 10,000 a day
# (https://developer.whoop.com/docs/developing/rate-limiting/). Summary tools read their
# collections side by side; this keeps a burst to a few requests, however many calls overlap.
MAX_CONCURRENT_REQUESTS = 4

# Limit both the number of extra GETs and the time spent waiting for rate limits.
MAX_RATE_LIMIT_RETRIES = 3
MAX_RATE_LIMIT_WAIT = 30.0

# Longest piece of a WHOOP error reply quoted in an exception message.
MAX_ERROR_DETAIL = 300

# How long to wait for another process's refresh before going ahead anyway. Longer than the
# HTTP timeout, so a healthy refresh always finishes first; a hung process can't block forever.
REFRESH_LOCK_TIMEOUT = 45.0

DEFAULT_SCOPES = [
    "read:profile",
    "read:body_measurement",
    "read:cycles",
    "read:sleep",
    "read:recovery",
    "read:workout",
    "offline",
]


# The scopes that let the tools read data; `offline` only gets the refresh token.
READ_SCOPES = [scope for scope in DEFAULT_SCOPES if scope != "offline"]


class WhoopAuthError(Exception):
    """A WHOOP call that failed.

    exchange_code sets `status`, WHOOP's HTTP status, whenever WHOOP answered, so None there
    means WHOOP couldn't be reached; `error` is the OAuth error code its reply named, if any.
    Other calls leave both None.
    """

    def __init__(self, message: str, *, status: int | None = None, error: str | None = None):
        super().__init__(message)
        self.status = status
        self.error = error


@dataclass
class _RetryBudget:
    retries: int = 0
    remaining: float = MAX_RATE_LIMIT_WAIT

    def next_delay(self, retry_after: str) -> float | None:
        """Reserve a wait for a 429, or stop if the next retry exceeds either limit."""
        if self.retries >= MAX_RATE_LIMIT_RETRIES or self.remaining <= 0:
            return None
        # Accept only non-negative seconds. Even a very long string of digits converts
        # to a float (possibly infinity), which the cap keeps out of asyncio.sleep.
        retry_after = retry_after.strip(" \t")
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", retry_after):
            delay = min(float(retry_after), MAX_RATE_LIMIT_WAIT)
        else:
            delay = 2 ** self.retries + random.uniform(0, 0.25)
        if delay > self.remaining:
            return None
        self.retries += 1
        self.remaining -= delay
        return delay


# All pages of a collect() share one allowance. Keep it local to the task so parallel
# collections on the same client don't spend each other's retries.
_collection_budget: ContextVar[_RetryBudget | None] = ContextVar("collection_budget", default=None)


def missing_scopes(granted: str | None) -> list[str]:
    """The READ_SCOPES that a token reply's `scope` value doesn't list.

    WHOOP lists the granted scopes there, separated by spaces ("offline other-scopes-requested"
    in https://developer.whoop.com/docs/developing/oauth). A value that names no read scope at
    all says nothing about them, so it counts as none missing rather than as all of them.
    """
    names = set(str(granted or "").split())
    if not names & set(READ_SCOPES):
        return []
    return [scope for scope in READ_SCOPES if scope not in names]


def _error_detail(resp: httpx.Response, *secrets: str | None) -> str:
    """A short description of a failed WHOOP reply that is safe to show and log.

    Prefers the OAuth `error`/`error_description` fields, drops control characters, caps the
    length and blanks out any of `secrets` (tokens, client secret) the reply echoes back.
    """
    try:
        body = resp.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and (body.get("error") or body.get("message")):
        parts = [str(body.get("error") or body.get("message"))]
        if body.get("error_description"):
            parts.append(str(body["error_description"]))
        text = ": ".join(parts)
    else:
        text = resp.text
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    text = " ".join("".join(ch if ch.isprintable() else " " for ch in text).split())
    if len(text) > MAX_ERROR_DETAIL:
        text = text[:MAX_ERROR_DETAIL] + "..."
    return text


def _oauth_error(resp: httpx.Response) -> str | None:
    """The OAuth `error` code of a failed reply (RFC 6749, section 5.2), if it names one."""
    body = _json_object(resp)
    code = body.get("error") if body else None
    if not isinstance(code, str):
        return None
    return "".join(ch for ch in code if " " <= ch <= "~")[:64] or None


def _json_object(resp: httpx.Response) -> dict[str, Any] | None:
    """The reply's body if it is a JSON object; None for anything else (a page, a list, empty)."""
    try:
        data = resp.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _try_lock(fd: int) -> bool:
    """Take the exclusive refresh lock on `fd` without waiting: False if another holds it.

    Raises OSError when the file system can't lock files. On Windows the lock covers the
    file's first byte: msvcrt.locking starts at the file position, and nothing moves it from 0.
    """
    if sys.platform == "win32":
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno == errno.EACCES:  # a locking violation: another descriptor holds it
                return False
            raise
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _unlock(fd: int) -> None:
    """Release a lock `_try_lock` took, before `fd` is closed.

    Closing the descriptor releases an flock at once. Windows releases a closed file's locks
    when it gets round to it, and its docs say to unlock before closing.
    """
    if sys.platform == "win32":
        with contextlib.suppress(OSError):  # closing the descriptor still releases it
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


def _consume_exception(task: asyncio.Task) -> None:
    """Mark a refresh task's exception as seen; its callers already got it, if any were left."""
    if not task.cancelled():
        task.exception()


class TokenStore:
    """JSON-file-backed store for the rotating WHOOP refresh token and cached access token.

    The first time it finds the file it checks, with config.ensure_private, that other users
    can't open it, in local and hosted mode alike. Only that once: a re-read follows a save by
    a whoop-mcp process, which writes the file owner-only.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = asyncio.Lock()
        self._cache: dict[str, Any] = {}
        self._stamp: tuple[int, int, int] | None = None
        self._checked = False
        self._load()

    def _file_stamp(self) -> tuple[int, int, int] | None:
        try:
            info = self.path.stat()
        except OSError:
            return None
        return (info.st_mtime_ns, info.st_size, info.st_ino)

    def _load(self) -> None:
        if not self._checked:
            self._checked = ensure_private(self.path) is not None
        self._stamp = self._file_stamp()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self._cache = data if isinstance(data, dict) else {}
        log.register_tokens(self._cache)

    def _reload_if_changed(self) -> None:
        """Pick up tokens another process wrote since this one last read or wrote the file.

        Only a change on disk triggers a reload, so a write that failed here never makes this
        process fall back to an older refresh token.
        """
        if self._file_stamp() != self._stamp:
            self._load()

    def _save(self) -> None:
        write_private_json(self.path, self._cache)
        self._stamp = self._file_stamp()

    def has_refresh_token(self) -> bool:
        return bool(self._cache.get("refresh_token"))

    async def get(self) -> dict[str, Any]:
        async with self._lock:
            self._reload_if_changed()
            return dict(self._cache)

    async def update(self, **fields: Any) -> None:
        async with self._lock:
            self._reload_if_changed()
            log.register_tokens(fields)
            self._cache.update(fields)
            self._save()

    async def discard_access_token(self, rejected: str) -> None:
        """Forget an access token WHOOP rejected, unless a newer one has already replaced it."""
        async with self._lock:
            self._reload_if_changed()
            if self._cache.get("access_token") == rejected:
                self._cache.update(access_token=None, expires_at=0)
                self._save()

    async def clear(self) -> None:
        async with self._lock:
            self._cache = {}
            if self.path.exists():
                self.path.unlink()
            self._stamp = None

    @contextlib.asynccontextmanager
    async def refresh_lock(self) -> AsyncIterator[None]:
        """Hold an exclusive lock on `<token file>.lock` while refreshing.

        WHOOP accepts a refresh token once; a second process refreshing with the same token
        would fail. Polls a non-blocking lock (flock on POSIX, msvcrt.locking on Windows) so
        the event loop stays free and a cancelled wait leaves nothing behind.
        """
        fd = None
        if fcntl is not None or sys.platform == "win32":
            flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
            try:
                fd = os.open(f"{self.path}.lock", flags, 0o600)
            except OSError:  # folder missing or read-only: no other process can share it
                fd = None
        if fd is None:
            yield
            return
        locked = False
        try:
            deadline = time.monotonic() + REFRESH_LOCK_TIMEOUT
            while True:
                try:
                    locked = _try_lock(fd)
                except OSError:  # no file locks on this file system: go ahead unlocked
                    break
                if locked or time.monotonic() >= deadline:
                    break
                await asyncio.sleep(0.05)
            yield
        finally:
            if locked:
                _unlock(fd)
            os.close(fd)  # closing the descriptor releases the lock


class WhoopClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        token_store: TokenStore,
        bootstrap_refresh_token: str | None = None,
        auth_hint: str = "Visit /auth to complete the WHOOP OAuth flow first.",
    ):
        log.register_secret(client_secret, bootstrap_refresh_token)
        self.client_id = client_id
        self.client_secret = client_secret
        self.store = token_store
        self.bootstrap_refresh_token = bootstrap_refresh_token
        self.auth_hint = auth_hint
        self._http = httpx.AsyncClient(timeout=30.0)
        self._sleep = asyncio.sleep
        self._refresh_task: asyncio.Task[str] | None = None
        self._slots: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None

    async def aclose(self) -> None:
        await self._http.aclose()

    async def exchange_code(self, code: str, redirect_uri: str) -> dict[str, Any]:
        """Exchange an authorization code for tokens (initial OAuth completion).

        Every failure, a network one included, raises WhoopAuthError, so a sign-in page can
        show its error instead of failing with a server error.
        """
        log.register_secret(code, rotating=True)
        started = time.perf_counter()
        try:
            resp = await self._http.post(
                TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.HTTPError as exc:
            # A timeout or network failure. Name only its kind: the exception carries the
            # request, whose body holds the code and the client secret.
            raise WhoopAuthError(
                f"Token exchange failed: could not reach WHOOP ({type(exc).__name__})."
            ) from None
        log.logger.info("sign-in: WHOOP answered the code exchange with %d in %s",
                        resp.status_code, log.since(started))
        if resp.status_code >= 400:
            detail = _error_detail(resp, code, self.client_secret)
            raise WhoopAuthError(
                f"Token exchange failed: {resp.status_code} {detail}",
                status=resp.status_code,
                error=_oauth_error(resp),
            )
        data = _json_object(resp)
        if not data or not data.get("access_token"):
            # A proxy or captive portal page, or a reply in a shape WHOOP doesn't send.
            raise WhoopAuthError(
                f"Token exchange failed: WHOOP's {resp.status_code} reply held no access token.",
                status=resp.status_code,
            )
        await self._persist_tokens(data)
        return data

    async def _persist_tokens(
        self, data: dict[str, Any], previous_refresh_token: str | None = None
    ) -> None:
        expires_at = int(time.time()) + int(data.get("expires_in", 3600)) - 60
        await self.store.update(
            access_token=data["access_token"],
            # A refresh reply without a new refresh token leaves the current one valid.
            refresh_token=data.get("refresh_token") or previous_refresh_token,
            expires_at=expires_at,
            scope=data.get("scope", ""),
        )

    async def _refresh(self) -> str:
        """Get a new access token, at most one refresh at a time.

        The refresh runs as its own task that callers wait on through asyncio.shield. WHOOP
        invalidates the old refresh token as soon as it answers, so if a caller is cancelled
        (an MCP client stops a tool call) mid-refresh, the new token must still be saved.
        """
        task = self._refresh_task
        if task is None or task.done():
            task = asyncio.get_running_loop().create_task(self._refresh_once())
            task.add_done_callback(_consume_exception)
            self._refresh_task = task
        return await asyncio.shield(task)

    def _usable_access(self, tokens: dict[str, Any]) -> str | None:
        access = tokens.get("access_token")
        if access and int(time.time()) < (tokens.get("expires_at") or 0):
            return access
        return None

    async def _refresh_once(self) -> str:
        tokens = await self.store.get()
        if not (tokens.get("refresh_token") or self.bootstrap_refresh_token):
            raise WhoopAuthError(f"No refresh token. {self.auth_hint}")

        async with self.store.refresh_lock():
            # Another process may have refreshed while this one waited: use its tokens.
            tokens = await self.store.get()
            access = self._usable_access(tokens)
            if access:
                log.logger.info("token refresh: another process refreshed first; using its token")
                return access

            refresh_token = tokens.get("refresh_token") or self.bootstrap_refresh_token
            if not refresh_token:
                raise WhoopAuthError(f"No refresh token. {self.auth_hint}")

            log.logger.info("token refresh: started")
            started = time.perf_counter()
            resp = await self._http.post(
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "scope": "offline",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            log.logger.info(
                "token refresh: WHOOP answered %d in %s", resp.status_code, log.since(started)
            )
            if resp.status_code >= 400:
                detail = _error_detail(resp, refresh_token, self.client_secret)
                raise WhoopAuthError(
                    f"Refresh failed: {resp.status_code} {detail}. {self.auth_hint}"
                )
            data = _json_object(resp)
            if not data or not data.get("access_token"):
                # The same check as exchange_code; the stored tokens stay as they are.
                raise WhoopAuthError(
                    f"Refresh failed: WHOOP's {resp.status_code} reply held no access token."
                )
            await self._persist_tokens(data, previous_refresh_token=refresh_token)
            log.logger.info(
                "token refresh: finished, %s",
                "new tokens saved" if data.get("refresh_token") else "new access token saved",
            )
            return data["access_token"]

    def _request_slots(self) -> asyncio.Semaphore:
        """The semaphore that caps requests in flight. One per event loop, since a semaphore
        that has made a caller wait can't be used from another loop."""
        loop = asyncio.get_running_loop()
        if self._slots is None or self._slots[0] is not loop:
            self._slots = (loop, asyncio.Semaphore(MAX_CONCURRENT_REQUESTS))
        return self._slots[1]

    async def _access_token(self) -> str:
        access = self._usable_access(await self.store.get())
        if access:
            return access
        return await self._refresh()

    async def request(
        self,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Authenticated GET. Retry the first 401 with a fresh token and back off on 429."""
        if not API_PATH.fullmatch(path) or {".", ".."} & set(path.split("/")):
            # Without the leading slash the path would run into the host part of the URL, and
            # the bearer token could go to another server. A ?, #, % or a . or .. segment would
            # let an id the tools didn't check add a query or reach another WHOOP endpoint.
            raise ValueError(
                "WHOOP API paths are /-separated segments of letters, digits and -._~ "
                f"(no . or .. segment); got {path[:40]!r}"
            )
        url = f"{WHOOP_API_BASE}{path}"
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}

        budget = _collection_budget.get() or _RetryBudget()
        refreshed = False
        while True:
            access = await self._access_token()
            started = time.perf_counter()
            async with self._request_slots():
                resp = await self._http.get(
                    url,
                    params=clean_params,
                    headers={"Authorization": f"Bearer {access}"},
                )
            log.logger.debug("GET %s params=%s -> %d in %s",
                             path, clean_params, resp.status_code, log.since(started))
            if resp.status_code == 401 and not refreshed:
                # Another process may already have replaced this token; keep its newer one.
                await self.store.discard_access_token(access)
                refreshed = True
                continue
            if resp.status_code == 429:
                delay = budget.next_delay(resp.headers.get("Retry-After", ""))
                if delay is None:
                    raise WhoopAuthError(
                        f"WHOOP rate limit reached (429) on {path}. Try again in a minute."
                    )
                # Don't hold a request slot while waiting. Recheck the token on wake-up.
                await self._sleep(delay)
                continue
            if resp.status_code >= 400:
                detail = _error_detail(resp, access)
                raise WhoopAuthError(f"WHOOP API {resp.status_code} on {path}: {detail}")
            data = _json_object(resp)
            if data is None:
                # WHOOP answers these reads with a JSON object. Anything else (a proxy's page,
                # an empty or cut-off body) gets this message, not a bare JSON parser error.
                raise WhoopAuthError(
                    f"WHOOP API {resp.status_code} on {path}: the reply was not a JSON object."
                )
            return data

    async def page(
        self,
        path: str,
        start: str,
        end: str,
        limit: int = MAX_PAGE_SIZE,
        next_token: str | None = None,
    ) -> dict[str, Any]:
        """One page of a WHOOP collection. Pass the returned next_token to get the next page."""
        return await self.request(
            path,
            params={
                "start": start,
                "end": end,
                "limit": max(1, min(limit, MAX_PAGE_SIZE)),
                "nextToken": next_token,
            },
        )

    async def collect(
        self,
        path: str,
        start: str,
        end: str,
        max_records: int = 200,
    ) -> list[dict[str, Any]]:
        """Follow next_token across pages and return up to max_records records."""
        records: list[dict[str, Any]] = []
        token: str | None = None
        context = _collection_budget.set(_RetryBudget())
        try:
            while len(records) < max_records:
                data = await self.page(path, start, end, MAX_PAGE_SIZE, token)
                records.extend(data.get("records", []))
                token = data.get("next_token")
                log.logger.debug("paging %s: %d records so far, %s",
                                 path, len(records), "more pages" if token else "last page")
                if not token:
                    break
        finally:
            _collection_budget.reset(context)
        if token:
            log.logger.debug("paging %s: stopped at the %d-record cap", path, max_records)
        return records[:max_records]

    async def collect_all(
        self, paths: Sequence[str], start: str, end: str, max_records: int = 200
    ) -> list[list[dict[str, Any]]]:
        """collect() each path over the same window at once; the lists come back in path order.

        Fails as collecting them one after another would: with the error of the first path, in
        order, whose collect fails. The paths after a failed one are cancelled at once, and no
        task is left running when this returns or raises.
        """
        tasks = [
            asyncio.create_task(self.collect(path, start, end, max_records)) for path in paths
        ]

        def stop_later(done: asyncio.Task[list[dict[str, Any]]]) -> None:
            # One after another, the paths after a failed one would never have been read.
            if not done.cancelled() and done.exception() is not None:
                for task in tasks[tasks.index(done) + 1 :]:
                    task.cancel()

        for task in tasks:
            task.add_done_callback(stop_later)
        try:
            return [await task for task in tasks]
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def authorize_url(self, redirect_uri: str, state: str, scopes: list[str] | None = None) -> str:
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scopes or DEFAULT_SCOPES),
            "state": state,
        }
        return f"{AUTH_URL}?{urlencode(params)}"
