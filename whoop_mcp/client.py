"""WHOOP API v2 client with OAuth refresh-token rotation.

WHOOP rotates refresh tokens on every refresh: each call to /oauth/oauth2/token
returns a NEW refresh_token that invalidates the old one. The latest token is
persisted to disk so restarts don't lose auth.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from .config import write_private_json

WHOOP_API_BASE = "https://api.prod.whoop.com"
TOKEN_URL = f"{WHOOP_API_BASE}/oauth/oauth2/token"
AUTH_URL = f"{WHOOP_API_BASE}/oauth/oauth2/auth"

# WHOOP caps collection pages at 25 records.
MAX_PAGE_SIZE = 25

DEFAULT_SCOPES = [
    "read:profile",
    "read:body_measurement",
    "read:cycles",
    "read:sleep",
    "read:recovery",
    "read:workout",
    "offline",
]


class WhoopAuthError(Exception):
    pass


class TokenStore:
    """JSON-file-backed store for the rotating WHOOP refresh token and cached access token."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = asyncio.Lock()
        self._cache: dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                self._cache = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._cache = {}

    def _save(self) -> None:
        write_private_json(self.path, self._cache)

    def has_refresh_token(self) -> bool:
        return bool(self._cache.get("refresh_token"))

    async def get(self) -> dict[str, Any]:
        async with self._lock:
            return dict(self._cache)

    async def update(self, **fields: Any) -> None:
        async with self._lock:
            self._cache.update(fields)
            self._save()

    async def clear(self) -> None:
        async with self._lock:
            self._cache = {}
            if self.path.exists():
                self.path.unlink()


class WhoopClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        token_store: TokenStore,
        bootstrap_refresh_token: str | None = None,
        auth_hint: str = "Visit /auth to complete the WHOOP OAuth flow first.",
    ):
        self.client_id = client_id
        self.client_secret = client_secret
        self.store = token_store
        self.bootstrap_refresh_token = bootstrap_refresh_token
        self.auth_hint = auth_hint
        self._http = httpx.AsyncClient(timeout=30.0)
        self._refresh_lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def exchange_code(self, code: str, redirect_uri: str) -> dict[str, Any]:
        """Exchange an authorization code for tokens (initial OAuth completion)."""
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
        if resp.status_code >= 400:
            raise WhoopAuthError(f"Token exchange failed: {resp.status_code} {resp.text}")
        data = resp.json()
        await self._persist_tokens(data)
        return data

    async def _persist_tokens(self, data: dict[str, Any]) -> None:
        expires_at = int(time.time()) + int(data.get("expires_in", 3600)) - 60
        await self.store.update(
            access_token=data["access_token"],
            refresh_token=data.get("refresh_token"),
            expires_at=expires_at,
            scope=data.get("scope", ""),
        )

    async def _refresh(self) -> str:
        """Use the stored refresh token to get a new access token."""
        async with self._refresh_lock:
            tokens = await self.store.get()
            now = int(time.time())
            access = tokens.get("access_token")
            expires_at = tokens.get("expires_at", 0)
            if access and now < expires_at:
                return access

            refresh_token = tokens.get("refresh_token") or self.bootstrap_refresh_token
            if not refresh_token:
                raise WhoopAuthError(f"No refresh token. {self.auth_hint}")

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
            if resp.status_code >= 400:
                raise WhoopAuthError(
                    f"Refresh failed: {resp.status_code} {resp.text}. {self.auth_hint}"
                )
            data = resp.json()
            await self._persist_tokens(data)
            return data["access_token"]

    async def _access_token(self) -> str:
        tokens = await self.store.get()
        access = tokens.get("access_token")
        expires_at = tokens.get("expires_at", 0)
        if access and int(time.time()) < expires_at:
            return access
        return await self._refresh()

    async def request(
        self,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Authenticated GET against the WHOOP API. Retries once on 401 by forcing refresh."""
        url = f"{WHOOP_API_BASE}{path}"
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}

        for attempt in range(2):
            access = await self._access_token()
            resp = await self._http.get(
                url,
                params=clean_params,
                headers={"Authorization": f"Bearer {access}"},
            )
            if resp.status_code == 401 and attempt == 0:
                await self.store.update(access_token=None, expires_at=0)
                continue
            if resp.status_code >= 400:
                raise WhoopAuthError(f"WHOOP API {resp.status_code} on {path}: {resp.text}")
            return resp.json()
        raise WhoopAuthError(f"WHOOP API failed twice on {path}")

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
        while len(records) < max_records:
            data = await self.page(path, start, end, MAX_PAGE_SIZE, token)
            records.extend(data.get("records", []))
            token = data.get("next_token")
            if not token:
                break
        return records[:max_records]

    def authorize_url(self, redirect_uri: str, state: str, scopes: list[str] | None = None) -> str:
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scopes or DEFAULT_SCOPES),
            "state": state,
        }
        return f"{AUTH_URL}?{urlencode(params)}"
