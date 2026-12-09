"""Where local mode keeps its files, and how it finds your WHOOP app credentials.

Standard library only, so the CLI can explain problems before any heavy imports.
"""
from __future__ import annotations

import functools
import json
import os
import secrets
import shlex
import stat
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

DEFAULT_REDIRECT_URI = "http://localhost:8765/callback"


def config_dir() -> Path:
    """Folder for tokens and saved credentials.

    Order: $WHOOP_MCP_HOME, then the platform's usual config folder: $APPDATA on Windows,
    else $XDG_CONFIG_HOME, else ~/.config. A variable that holds a relative path is ignored,
    as the XDG Base Directory spec says for its own: it would put your tokens in whatever
    folder the MCP client starts whoop-mcp in. Each one ignored is named once on stderr.
    """
    folder, ignored = _resolve_config_dir()
    for name in ignored:
        _notice(
            f"ignoring {name}={os.environ[name]!r}: it isn't a full path, so it would depend "
            f"on the folder whoop-mcp starts in. Using {folder}."
        )
    return folder


def ignored_settings() -> list[str]:
    """The variables config_dir() ignores because they hold a relative path."""
    return _resolve_config_dir()[1]


def _resolve_config_dir() -> tuple[Path, list[str]]:
    ignored: list[str] = []

    def absolute(name: str, expand_user: bool = False) -> Path | None:
        value = os.environ.get(name)
        if not value:
            return None
        path = Path(value).expanduser() if expand_user else Path(value)
        if path.is_absolute():
            return path
        ignored.append(name)
        return None

    override = absolute("WHOOP_MCP_HOME", expand_user=True)
    if override is not None:
        return override, ignored
    if sys.platform == "win32":
        base = absolute("APPDATA") or Path.home() / "AppData" / "Roaming"
    else:
        base = absolute("XDG_CONFIG_HOME") or Path.home() / ".config"
    return base / "whoop-mcp", ignored


def token_path() -> Path:
    override = os.environ.get("TOKEN_STORE_PATH")
    if override:
        return Path(override).expanduser()
    return config_dir() / "tokens.json"


def credentials_path() -> Path:
    return config_dir() / "credentials.json"


def redirect_uri() -> str:
    return os.environ.get("WHOOP_REDIRECT_URI", DEFAULT_REDIRECT_URI)


@functools.cache
def _notice(message: str) -> None:
    """Say something once per process on stderr, never stdout: stdout is the MCP channel."""
    print(f"whoop-mcp: {message}", file=sys.stderr)


def ensure_private(path: Path) -> str | None:
    """Check that other users can't open an existing secrets file; return what was found.

    A file that was copied, restored from a backup or unzipped can arrive readable by others,
    and stays so until whoop-mcp next rewrites it. On POSIX that means group or others have
    any access, and the fix is mode 0600. On Windows it means the file's access list lets in
    anyone but you and SYSTEM, and the fix is the list _create_private_file gives each file it
    writes: you and SYSTEM only, nothing inherited from the folder. A file you own is fixed;
    one you don't own, or can't change, is left as it is. Either is said once on stderr.

    Returns None when there is no file, else "private", "tightened" or "exposed"; on Windows
    "unchecked" when the access list can't be read.
    """
    if sys.platform == "win32":
        try:
            access = _windows_access(path)
            if access is None:
                return None
            owner, others = access
            mine = (_windows_token_sid(TOKEN_USER), _windows_token_sid(TOKEN_OWNER))
        except OSError:
            return "unchecked"
        if not others:
            return "private"
        found = "access list not limited to you and SYSTEM"
        yours = owner in mine
        command = _icacls_command(path, others)
        result, tighten = "you and SYSTEM only", functools.partial(_make_windows_private, path)
    else:
        try:
            info = path.stat()
        except OSError:  # no file, or its folder can't be read: nothing to load either
            return None
        mode = stat.S_IMODE(info.st_mode)
        if not mode & 0o077:
            return "private"
        found = f"mode {mode:04o}"
        yours = info.st_uid == os.geteuid()
        command = f"chmod 600 {shlex.quote(str(path))}"
        result, tighten = "0600", functools.partial(os.chmod, path, 0o600)
    if yours:
        try:
            tighten()
        except OSError as exc:
            problem, fix = f"changing that failed ({exc.strerror or exc})", "Run"
        else:
            _notice(f"other users could open {path} ({found}); changed it to {result}.")
            return "tightened"
    else:
        problem, fix = "the file isn't yours, so whoop-mcp can't change that", "Have its owner run"
    _notice(f"warning: other users can open {path} ({found}), and {problem}. {fix}: {command}")
    return "exposed"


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
    """Return (client_id, client_secret) from credentials.json alone, ignoring the environment.

    The file is checked with ensure_private first.
    """
    path = credentials_path()
    if path.exists():
        ensure_private(path)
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


# Windows security identifiers and the constants the calls below use.
SYSTEM_SID = "S-1-5-18"
EVERYONE_SID = "S-1-1-0"
TOKEN_USER, TOKEN_OWNER = 1, 4  # TOKEN_INFORMATION_CLASS: your account; the owner new files get
SE_FILE_OBJECT = 1
OWNER_SECURITY_INFORMATION, DACL_SECURITY_INFORMATION = 0x1, 0x4
PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000  # take nothing from the folder's list
# Access control entry types that grant access. In ACCESS_ALLOWED (0) and
# ACCESS_ALLOWED_CALLBACK (9) entries the account's SID follows a 4-byte header and a 4-byte
# mask; the others (compound, and object entries for directory objects) are laid out otherwise.
GRANTING_ACE_TYPES = {0, 4, 5, 9, 11}
INHERIT_ONLY_ACE = 0x08  # an entry for files created inside a folder, not for this one


# Each helper below starts with a platform check, so mypy, which runs on Linux, skips the
# Windows-only ctypes calls after it.


@functools.cache
def _windows_api() -> tuple[Any, Any, Callable[[int], None]]:
    """advapi32 and kernel32 through ctypes, and a check that raises the last Windows error."""
    if sys.platform != "win32":
        raise OSError("Windows only")
    import ctypes
    from ctypes import c_void_p, wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [c_void_p]
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, c_void_p, wintypes.DWORD,
        wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE

    def check(ok: int) -> None:
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    return advapi32, kernel32, check


def _windows_sid_text(sid: Any) -> str:
    """A SID (a pointer to one) as text, such as S-1-5-18."""
    if sys.platform != "win32":
        raise OSError("Windows only")
    import ctypes
    from ctypes import byref, c_void_p

    advapi32, kernel32, check = _windows_api()
    text = c_void_p()
    check(advapi32.ConvertSidToStringSidW(sid, byref(text)))
    try:
        return ctypes.wstring_at(text)
    finally:
        kernel32.LocalFree(text)


@functools.cache
def _windows_token_sid(kind: int) -> str:
    """A SID from this process's token: TOKEN_USER for your account, TOKEN_OWNER for the
    owner the files you create get (your account, or Administrators when elevated)."""
    if sys.platform != "win32":
        raise OSError("Windows only")
    import ctypes
    from ctypes import byref, c_void_p, wintypes

    advapi32, kernel32, check = _windows_api()
    # -1: this process; 8: TOKEN_QUERY.
    token, size = wintypes.HANDLE(), wintypes.DWORD()
    check(advapi32.OpenProcessToken(wintypes.HANDLE(-1), 8, byref(token)))
    try:
        advapi32.GetTokenInformation(token, kind, None, 0, byref(size))
        info = ctypes.create_string_buffer(size.value)
        check(advapi32.GetTokenInformation(token, kind, info, size, byref(size)))
    finally:
        kernel32.CloseHandle(token)
    return _windows_sid_text(c_void_p.from_buffer(info))  # both start with a pointer to the SID


def _private_descriptor() -> Any:
    """A new security descriptor whose access list is _create_private_file's; free it with
    LocalFree. Protected (P): nothing inherited; full access (FA) for you and SYSTEM (SY)."""
    if sys.platform != "win32":
        raise OSError("Windows only")
    from ctypes import byref, c_void_p

    advapi32, _, check = _windows_api()
    sddl = f"D:P(A;;FA;;;{_windows_token_sid(TOKEN_USER)})(A;;FA;;;SY)"
    descriptor = c_void_p()
    convert = advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW
    check(convert(sddl, 1, byref(descriptor), None))
    return descriptor


def _windows_access(path: Path) -> tuple[str, list[str | None]] | None:
    """Return the file's owner and who else its access list lets in, or None if there's no file.

    Who else: the SID of each entry that grants an account other than you and SYSTEM any
    access, or None for a granting entry of another layout, whose account isn't read. With no
    list at all Windows lets everyone in, which reads as Everyone. Raises OSError when the
    list can't be read.
    """
    if sys.platform != "win32":
        raise OSError("Windows only")
    import ctypes
    from ctypes import byref, c_void_p

    advapi32, kernel32, check = _windows_api()
    owner, dacl, descriptor = c_void_p(), c_void_p(), c_void_p()
    error = advapi32.GetNamedSecurityInfoW(
        str(path), SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
        byref(owner), None, byref(dacl), None, byref(descriptor),
    )
    if error in (2, 3):  # ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND
        return None
    if error:
        raise ctypes.WinError(error)
    try:
        if not dacl.value:
            return _windows_sid_text(owner), [EVERYONE_SID]
        you_and_system = {_windows_token_sid(TOKEN_USER), SYSTEM_SID}
        others: list[str | None] = []
        count = int.from_bytes(ctypes.string_at(dacl.value + 4, 2), "little")  # ACL.AceCount
        for index in range(count):
            ace = c_void_p()
            check(advapi32.GetAce(dacl, index, byref(ace)))
            kind, flags = ctypes.string_at(ace.value, 2)  # ACE_HEADER.AceType, .AceFlags
            if kind not in GRANTING_ACE_TYPES or flags & INHERIT_ONLY_ACE:
                continue
            sid = _windows_sid_text(c_void_p(ace.value + 8)) if kind in (0, 9) else None
            if sid not in you_and_system:
                others.append(sid)
        return _windows_sid_text(owner), others
    finally:
        kernel32.LocalFree(descriptor)


def _make_windows_private(path: Path) -> None:
    """Replace an existing file's access list with the one _create_private_file sets."""
    if sys.platform != "win32":
        raise OSError("Windows only")
    import ctypes
    from ctypes import byref, c_void_p, wintypes

    advapi32, kernel32, check = _windows_api()
    descriptor = _private_descriptor()
    try:
        present, dacl, defaulted = wintypes.BOOL(), c_void_p(), wintypes.BOOL()
        check(advapi32.GetSecurityDescriptorDacl(
            descriptor, byref(present), byref(dacl), byref(defaulted)
        ))
        flags = wintypes.DWORD(DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION)
        error = advapi32.SetNamedSecurityInfoW(
            str(path), SE_FILE_OBJECT, flags, None, None, dacl, None
        )
        if error:
            raise ctypes.WinError(error)
    finally:
        kernel32.LocalFree(descriptor)


def _icacls_command(path: Path, others: list[str | None]) -> str:
    """The icacls command that cuts `path` off from its folder's list, gives you and SYSTEM
    full access and takes away what `others` were granted."""
    me = _windows_token_sid(TOKEN_USER)
    command = f'icacls "{path}" /inheritance:r /grant:r *{me}:F *{SYSTEM_SID}:F'
    named = [f"*{sid}" for sid in dict.fromkeys(others) if sid]
    return f"{command} /remove:g {' '.join(named)}" if named else command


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

    _, kernel32, _ = _windows_api()
    descriptor = _private_descriptor()
    invalid = wintypes.HANDLE(-1).value
    try:
        attributes = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor.value, False)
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
    finally:
        kernel32.LocalFree(descriptor)
    raise FileExistsError(f"No free temporary file name in {folder}")
