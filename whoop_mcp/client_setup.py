"""`whoop-mcp add CLIENT`: add whoop-mcp to an MCP client's own config in one command.

Claude Desktop, Cursor and VS Code read a JSON file, which `add` edits. It changes only the
`whoop` entry (`whoop-demo` with --demo) and keeps every other key and server. It copies the old
file to a timestamped backup next to it first, then writes the new file atomically. It leaves a
file that isn't valid JSON as it is. A second run finds the entry already there and changes
nothing.

Codex and Claude Code each have their own command for this, so `add` prints that command and
runs nothing. Codex keeps its servers in TOML, which Python's standard library can read
(tomllib) but not write. Claude Code keeps them in ~/.claude.json with the rest of its settings,
and its docs add servers with `claude mcp add`.

Where each JSON file is, from each client's own docs (checked Dec 2026):

- Claude Desktop: ~/Library/Application Support/Claude/claude_desktop_config.json on macOS and
  %APPDATA%\\Claude\\claude_desktop_config.json on Windows. The docs give no Linux path.
  https://modelcontextprotocol.io/docs/develop/connect-local-servers
  The Microsoft Store (MSIX) install runs as a packaged app. Windows opens a packaged app's
  AppData files from a private per-package copy when one exists, and from the real AppData
  only when there is none:
  https://learn.microsoft.com/windows/msix/desktop/flexible-virtualization
  Packaged apps keep that data under %LOCALAPPDATA%\\Packages\\<package>\\LocalCache:
  https://learn.microsoft.com/fslogix/troubleshooting-appx-issues
  For Claude Desktop that is ...\\Packages\\Claude_<id>\\LocalCache\\Roaming\\Claude\\, as
  reported in https://github.com/anthropics/claude-code/issues/26073. When such a copy of the
  config exists, the app reads it, so that copy is the file `add` changes.
- Cursor: ~/.cursor/mcp.json on every system, an "mcpServers" object whose stdio entries take
  "type": "stdio". https://docs.grok.com/build/agents-window/mcp (cursor.com/docs/mcp
  redirects there)
- VS Code: the user profile's mcp.json, a "servers" object whose stdio entries need
  "type": "stdio". https://code.visualstudio.com/docs/agents/reference/mcp-configuration
  The default profile's files are in %APPDATA%\\Code\\User (Windows),
  ~/Library/Application Support/Code/User (macOS) and ~/.config/Code/User (Linux).
  https://code.visualstudio.com/docs/configure/settings
"""
from __future__ import annotations

import difflib
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import token_path

PACKAGE = "mcp-whoop"  # on PyPI; `uvx mcp-whoop` runs its `mcp-whoop` command

CLIENTS = ("claude-desktop", "cursor", "vscode", "codex", "claude-code")

# Keys that say how a client starts or reaches a server. An existing entry's other keys, such as
# the "env" that docs/troubleshooting.md has people add, are kept when `add` updates it.
LAUNCH_KEYS = frozenset({"type", "command", "args", "url", "headers"})

FIRST_QUESTION = "How am I doing today?"
FIRST_DEMO_QUESTION = "How has my HRV moved over the last 30 days?"
VSCODE_GUIDE = "https://github.com/workblock100/whoop-mcp/blob/main/docs/clients/vscode.md"


@dataclass(frozen=True)
class JsonClient:
    title: str
    servers_key: str  # the top-level object that holds the servers
    stdio_type: bool  # whether an entry carries "type": "stdio"
    restart: str  # {name} is the server's name


JSON_CLIENTS = {
    "claude-desktop": JsonClient(
        "Claude Desktop",
        "mcpServers",
        False,
        "Quit Claude Desktop completely and open it again (closing its window isn't enough).",
    ),
    "cursor": JsonClient(
        "Cursor", "mcpServers", True, "Restart Cursor, and check that {name} is switched on."
    ),
    "vscode": JsonClient(
        "VS Code",
        "servers",
        True,
        "Restart VS Code, and accept its prompt to trust and start {name}.",
    ),
}


class ConfigFileError(Exception):
    """The config file can't be read or merged safely; nothing was changed."""


@dataclass(frozen=True)
class Change:
    path: Path
    status: str  # "added", "updated" or "unchanged"
    diff: str
    backup: Path | None = None


def server_name(demo: bool) -> str:
    return "whoop-demo" if demo else "whoop"


def server_args(demo: bool) -> list[str]:
    return [PACKAGE, "demo"] if demo else [PACKAGE]


def server_entry(client: str, demo: bool) -> dict[str, Any]:
    """The entry docs/clients/ gives this client: `uvx mcp-whoop`, as `whoop-mcp config` prints."""
    entry: dict[str, Any] = {"type": "stdio"} if JSON_CLIENTS[client].stdio_type else {}
    entry.update(command="uvx", args=server_args(demo))
    return entry


def config_paths(
    client: str,
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> list[Path]:
    """The config file(s) to change for a JSON client; empty when its docs give no path here."""
    platform = platform or sys.platform
    env = os.environ if env is None else env
    home = home or Path.home()

    def appdata(name: str, fallback: str) -> Path:
        value = env.get(name)
        return Path(value) if value else home / "AppData" / fallback

    if client == "cursor":
        return [home / ".cursor" / "mcp.json"]
    if client == "vscode":
        if platform == "win32":
            user = appdata("APPDATA", "Roaming") / "Code" / "User"
        elif platform == "darwin":
            user = home / "Library" / "Application Support" / "Code" / "User"
        else:
            user = home / ".config" / "Code" / "User"
        return [user / "mcp.json"]
    if client == "claude-desktop":
        if platform == "darwin":
            return [home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"]
        if platform == "win32":
            packages = appdata("LOCALAPPDATA", "Local") / "Packages"
            packaged = sorted(
                path
                for path in packages.glob("Claude_*/LocalCache/Roaming/Claude/claude_desktop_config.json")
                if path.is_file()
            )
            return packaged or [appdata("APPDATA", "Roaming") / "Claude" / "claude_desktop_config.json"]
        return []
    raise ValueError(f"not a JSON config client: {client}")


def _indent(text: str) -> str | int:
    """The file's own indent: the leading whitespace of its first indented line, else 2."""
    for line in text.splitlines():
        body = line.lstrip(" \t")
        if body and len(body) < len(line):
            return line[: len(line) - len(body)]
    return 2


def merge_entry(
    path: Path, servers_key: str, name: str, entry: dict[str, Any], dry_run: bool = False
) -> Change:
    """Add or update `name` under `servers_key` in the JSON file at `path`, changing nothing else.

    Raises ConfigFileError, having written nothing, when the file isn't UTF-8 JSON holding an
    object, or its `servers_key` isn't an object. An empty file counts as an empty config.
    """
    target = path.resolve() if path.is_symlink() else path  # keep a dotfiles symlink a symlink
    try:
        raw: bytes | None = target.read_bytes()
    except FileNotFoundError:
        raw = None
    except OSError as exc:
        raise ConfigFileError(f"Can't read {target}: {exc.strerror or exc}.") from None
    before = ""
    data: Any = {}
    if raw is not None:
        try:
            before = raw.decode("utf-8-sig")  # Notepad may have saved it with a BOM
        except UnicodeDecodeError:
            raise ConfigFileError(f"{target} isn't UTF-8 text.") from None
        if before.strip():
            try:
                data = json.loads(before)
            except json.JSONDecodeError as exc:
                raise ConfigFileError(
                    f"{target} isn't valid JSON (line {exc.lineno}, column {exc.colno}: {exc.msg})."
                ) from None
    if not isinstance(data, dict):
        raise ConfigFileError(f"{target} doesn't hold a JSON object.")
    servers = data.setdefault(servers_key, {})
    if not isinstance(servers, dict):
        raise ConfigFileError(f'"{servers_key}" in {target} isn\'t a JSON object.')

    old = servers.get(name)
    kept = {k: v for k, v in old.items() if k not in LAUNCH_KEYS} if isinstance(old, dict) else {}
    new = {**entry, **kept}
    if old == new:
        return Change(target, "unchanged", "")
    servers[name] = new
    after = json.dumps(data, indent=_indent(before), ensure_ascii=False) + "\n"
    diff = "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=str(target) if raw is not None else "/dev/null",
            tofile=str(target),
        )
    )
    change = Change(target, "updated" if old is not None else "added", diff)
    if dry_run:
        return change

    target.parent.mkdir(parents=True, exist_ok=True)
    backup = _backup(target, raw) if raw is not None else None
    try:
        _write_atomically(target, after.encode("utf-8"), keep_mode=raw is not None)
    except OSError:
        if backup:
            backup.unlink(missing_ok=True)
        raise
    return Change(target, change.status, diff, backup)


def _backup(path: Path, raw: bytes) -> Path:
    """Copy the file's old bytes to <name>.<YYYYmmdd-HHMMSS>.bak beside it, never overwriting."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for n in range(1, 100):
        backup = path.with_name(f"{path.name}.{stamp}{'' if n == 1 else f'-{n}'}.bak")
        try:
            with open(backup, "xb") as file:
                file.write(raw)
        except FileExistsError:
            continue
        shutil.copymode(path, backup)  # as private as the file it copies
        return backup
    raise ConfigFileError(f"Couldn't find a free backup name next to {path}.")


def _write_atomically(path: Path, content: bytes, keep_mode: bool) -> None:
    """Write `content` to a new file beside `path`, then rename it over `path` in one step."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp = Path(name)
    try:
        with open(fd, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        if keep_mode:
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _snippet(client: str, demo: bool) -> str:
    """The whole config a user could paste into an empty file."""
    servers = {server_name(demo): server_entry(client, demo)}
    return json.dumps({JSON_CLIENTS[client].servers_key: servers}, indent=2)


def _next_steps(restart: str, demo: bool) -> None:
    if not demo and not token_path().exists():
        print("whoop-mcp hasn't connected to WHOOP on this computer yet: run `whoop-mcp auth` first.")
    print(restart)
    print(f'Then ask: "{FIRST_DEMO_QUESTION if demo else FIRST_QUESTION}"')


def _print_command(client: str, demo: bool) -> int:
    name, launch = server_name(demo), " ".join(["uvx", *server_args(demo)])
    if client == "codex":
        print(
            "Codex keeps its MCP servers in ~/.codex/config.toml. Python's standard library can "
            "read TOML but not write it, so whoop-mcp leaves that file to Codex's own command. "
            "Run:"
        )
        print(f"\n  codex mcp add {name} -- {launch}\n")
        restart = "Start a new Codex session."
    else:
        print(
            "Claude Code keeps its MCP servers in ~/.claude.json with the rest of its settings, "
            "and its docs add servers with its own command, so whoop-mcp leaves that file alone. "
            "Run:"
        )
        print(f"\n  claude mcp add --transport stdio {name} -- {launch}\n")
        print(f"Put --scope user before {name} to use it in all your projects, not just this one.")
        restart = "Start a new Claude Code session."
    _next_steps(restart, demo)
    return 0


def add_client(
    client: str,
    demo: bool = False,
    dry_run: bool = False,
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> int:
    """Run `whoop-mcp add`: report on stdout, problems on stderr. Returns the exit status."""
    if client not in JSON_CLIENTS:
        return _print_command(client, demo)
    spec, name = JSON_CLIENTS[client], server_name(demo)
    paths = config_paths(client, platform, env, home)
    if not paths:
        print(
            f"{spec.title}'s docs give its config file's location for macOS and Windows only, so "
            f"whoop-mcp can't find it on this system. Add this to it yourself:\n"
            f"{_snippet(client, demo)}",
            file=sys.stderr,
        )
        return 1
    for path in paths:
        new_folder = not path.parent.exists()
        try:
            change = merge_entry(path, spec.servers_key, name, server_entry(client, demo), dry_run)
        except (ConfigFileError, OSError) as exc:
            reason = str(exc) if isinstance(exc, ConfigFileError) else f"Can't write {path}: {exc}."
            print(
                f"{reason} The file was left as it was. Fix it, or add the {name} entry to it "
                f"yourself:\n{_snippet(client, demo)}",
                file=sys.stderr,
            )
            return 1
        if change.status == "unchanged":
            print(f"{spec.title} already has this {name} entry in {change.path}. Nothing changed.")
            continue
        if dry_run:
            verb = "add" if change.status == "added" else "update"
            print(f"Dry run: this would {verb} {name} in {change.path}:\n")
            print(change.diff)
            print("Nothing was written.")
            continue
        where = "to" if change.status == "added" else "in"
        print(f"{change.status.capitalize()} {name} {where} {spec.title}'s config: {change.path}")
        if change.backup:
            print(f"The previous file is saved as {change.backup}")
        if new_folder:
            print(
                f"{path.parent} didn't exist, so whoop-mcp created it. Check that {spec.title} "
                "is installed."
            )
    if client == "vscode":
        print(
            "That is the mcp.json of VS Code's default profile. For another profile, or for the "
            f"Copilot config file, see {VSCODE_GUIDE}"
        )
    if not dry_run:
        _next_steps(spec.restart.format(name=name), demo)
    return 0
