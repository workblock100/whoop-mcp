"""Where local mode keeps its files, and how it finds your WHOOP app credentials.

Standard library only, so the CLI can explain problems before any heavy imports.
"""
from __future__ import annotations

import contextlib
import json
import os
import secrets
import sys
import tempfile
from collections.abc import Iterator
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
    fd, tmp = _create_private_file(parent, f".{path.name}.")
    try:
        with open(fd, "w", encoding="utf-8") as file:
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
        except (OSError, json.JSONDecodeError):
            return None
        if data.get("client_id") and data.get("client_secret"):
            return data["client_id"], data["client_secret"]
    return None


def save_credentials(client_id: str, client_secret: str) -> Path:
    path = credentials_path()
    write_private_json(path, {"client_id": client_id, "client_secret": client_secret})
    return path


def _create_private_file(folder: Path, prefix: str) -> tuple[int, Path]:
    """Create a new, randomly named file that only you can open; return (descriptor, path).

    POSIX: mkstemp opens it with O_EXCL and mode 0600. Windows ignores POSIX mode bits, and
    a new file would take its folder's access list, which is private in your profile folder
    but not in a shared one (WHOOP_MCP_HOME or TOKEN_STORE_PATH elsewhere). Setting a list
    afterwards is too late, as Windows keeps handles opened before the change. So there the
    file is created with a list for you and SYSTEM only, inheriting nothing from the folder,
    and opened unshared.
    """
    if sys.platform != "win32":
        fd, name = tempfile.mkstemp(dir=folder, prefix=prefix)
        return fd, Path(name)
    import ctypes
    import msvcrt
    from ctypes import byref, c_void_p, wintypes

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [
            ("nLength", wintypes.DWORD),
            ("lpSecurityDescriptor", c_void_p),
            ("bInheritHandle", wintypes.BOOL),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, c_void_p, wintypes.DWORD,
        wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    invalid = wintypes.HANDLE(-1).value
    with _owner_only_descriptor() as descriptor:
        attributes = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
        for _ in range(100):
            path = folder / f"{prefix}{secrets.token_hex(8)}"
            # GENERIC_WRITE, no sharing, CREATE_NEW, FILE_ATTRIBUTE_NORMAL.
            handle = kernel32.CreateFileW(
                str(path), 0x40000000, 0, byref(attributes), 1, 0x80, None
            )
            if handle != invalid:
                return msvcrt.open_osfhandle(handle, 0), path  # 0: binary, like mkstemp's
            error = ctypes.get_last_error()
            if error != 80:  # ERROR_FILE_EXISTS: try another name
                raise ctypes.WinError(error)
    raise FileExistsError(f"No free temporary file name in {folder}")


@contextlib.contextmanager
def _owner_only_descriptor() -> Iterator[int | None]:
    """Windows: a security descriptor that lets only you and SYSTEM open a file.

    Its access list is protected, so a file created with it inherits nothing from its folder.
    """
    assert sys.platform == "win32"  # only _create_private_file uses it, on Windows
    import ctypes
    from ctypes import byref, c_void_p, wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [c_void_p]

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
    descriptor = c_void_p()
    convert = advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW
    check(convert(sddl, 1, byref(descriptor), None))
    try:
        yield descriptor.value
    finally:
        kernel32.LocalFree(descriptor)
