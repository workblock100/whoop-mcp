"""Compatibility shim: the client now lives in whoop_mcp.client."""
from whoop_mcp.client import (  # noqa: F401
    AUTH_URL,
    DEFAULT_SCOPES,
    TOKEN_URL,
    WHOOP_API_BASE,
    TokenStore,
    WhoopAuthError,
    WhoopClient,
)
