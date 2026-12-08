"""Where local mode keeps its files, and how it finds your WHOOP app credentials.

Standard library only, so the CLI can explain problems before any heavy imports.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

DEFAULT_REDIRECT_URI = "http://localhost:8765/callback"


def config_dir() -> Path:
    """Folder for tokens and saved credentials.

    Order: $WHOOP_MCP_HOME, then the platform's usual config folder.
    """
    override = os.environ.get("WHOOP_MCP_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "whoop-mcp"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "whoop-mcp"


def token_path() -> Path:
    override = os.environ.get("TOKEN_STORE_PATH")
    if override:
        return Path(override).expanduser()
    return config_dir() / "tokens.json"


def credentials_path() -> Path:
    return config_dir() / "credentials.json"


def redirect_uri() -> str:
    return os.environ.get("WHOOP_REDIRECT_URI", DEFAULT_REDIRECT_URI)


def write_private_json(path: Path, data: dict) -> None:
    """Write JSON atomically with owner-only permissions (0600 on POSIX).

    A folder this creates is owner-only (0700). An existing folder is tightened only when it
    is whoop-mcp's own config folder, so a TOKEN_STORE_PATH in the current directory or your
    home folder doesn't change that folder's permissions. The data reaches the disk before
    the rename: WHOOP invalidates the old refresh token as soon as it issues a new one, so a
    crash must not leave an empty token file behind.
    """
    parent = path.parent
    created = not parent.exists()
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix" and (created or parent == config_dir()):
        try:
            os.chmod(parent, 0o700)
        except OSError:
            pass
    # mkstemp underneath: a new, randomly named file opened with O_EXCL and mode 0600.
    file = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=parent, prefix=f".{path.name}.", delete=False
    )
    tmp = Path(file.name)
    try:
        with file:
            json.dump(data, file, indent=2)
            file.flush()
            os.fsync(file.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _env_setting(name: str) -> str:
    """Read a setting from the environment, treating an unfilled `${...}` placeholder as unset.

    The Claude Desktop extension passes its optional settings as `${user_config.*}`
    placeholders; a host that leaves an empty one unreplaced must not hide the saved file.
    """
    value = os.environ.get(name, "").strip()
    return "" if value.startswith("${") else value


def load_credentials() -> tuple[str, str] | None:
    """Return (client_id, client_secret) from the environment, else from the saved file."""
    client_id = _env_setting("WHOOP_CLIENT_ID")
    client_secret = _env_setting("WHOOP_CLIENT_SECRET")
    if client_id and client_secret:
        return client_id, client_secret
    path = credentials_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if data.get("client_id") and data.get("client_secret"):
            return data["client_id"], data["client_secret"]
    return None


def save_credentials(client_id: str, client_secret: str) -> Path:
    path = credentials_path()
    write_private_json(path, {"client_id": client_id, "client_secret": client_secret})
    return path
