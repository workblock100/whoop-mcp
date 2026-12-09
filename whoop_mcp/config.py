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
    """Write JSON atomically with owner-only permissions (0600 on POSIX, an ACL on Windows).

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
            try:
                _restrict_to_current_user(tmp)  # before any secret is written
            except OSError:
                pass  # no access lists to set (FAT drives, some network shares)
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
    return saved_credentials()


def saved_credentials() -> tuple[str, str] | None:
    """Return (client_id, client_secret) from credentials.json alone, ignoring the environment."""
    path = credentials_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):  # unreadable, not UTF-8, or not JSON
            return None
        if isinstance(data, dict) and data.get("client_id") and data.get("client_secret"):
            return data["client_id"], data["client_secret"]
    return None


def save_credentials(client_id: str, client_secret: str) -> Path:
    path = credentials_path()
    write_private_json(path, {"client_id": client_id, "client_secret": client_secret})
    return path


def _restrict_to_current_user(path: Path) -> None:
    """Windows: let only you and SYSTEM open the file, as mode 0600 does on POSIX.

    Windows ignores POSIX mode bits, so a new file takes its folder's access list. That is
    private in your profile folder but not in a shared one (WHOOP_MCP_HOME or TOKEN_STORE_PATH
    elsewhere). This replaces the list and stops it inheriting from the folder.
    """
    if sys.platform != "win32":
        return  # mkstemp already created the file 0600
    import ctypes
    from ctypes import byref, c_void_p, wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [c_void_p]
    advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, c_void_p, c_void_p, c_void_p, c_void_p
    ]

    def check(ok: int) -> None:
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    # Your account's SID from this process's token (-1: this process, 8: TOKEN_QUERY, 1: TokenUser).
    token, size = wintypes.HANDLE(), wintypes.DWORD()
    check(advapi32.OpenProcessToken(wintypes.HANDLE(-1), 8, byref(token)))
    try:
        advapi32.GetTokenInformation(token, 1, None, 0, byref(size))
        token_user = ctypes.create_string_buffer(size.value)
        check(advapi32.GetTokenInformation(token, 1, token_user, size, byref(size)))
    finally:
        kernel32.CloseHandle(token)
    sid_text = c_void_p()  # TOKEN_USER starts with a pointer to the SID
    check(advapi32.ConvertSidToStringSidW(c_void_p.from_buffer(token_user), byref(sid_text)))
    try:
        # Protected (P): nothing inherited; full access (FA) for you and for SYSTEM (SY).
        sddl = f"D:P(A;;FA;;;{ctypes.wstring_at(sid_text)})(A;;FA;;;SY)"
    finally:
        kernel32.LocalFree(sid_text)
    descriptor, dacl, present, defaulted = c_void_p(), c_void_p(), wintypes.BOOL(), wintypes.BOOL()
    convert = advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW
    check(convert(sddl, 1, byref(descriptor), None))
    try:
        check(advapi32.GetSecurityDescriptorDacl(descriptor, byref(present), byref(dacl),
                                                 byref(defaulted)))
        # 1: SE_FILE_OBJECT. DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION.
        error = advapi32.SetNamedSecurityInfoW(str(path), 1, 0x80000004, None, None, dacl, None)
        if error:
            raise ctypes.WinError(error)
    finally:
        kernel32.LocalFree(descriptor)
