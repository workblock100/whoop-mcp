"""Check a packed Claude Desktop extension (.mcpb) before anyone installs it.

1. The archive holds exactly the files the extension needs: no tests, CI files, tokens or
   saved credentials.
2. Unpacked into a new folder, it starts with the manifest's own command (`uv run ...`),
   with each ${...} placeholder filled the way an MCPB host fills it when the optional
   settings are left empty. It must list the manifest's tools and answer a tool call with the
   `whoop-mcp auth` hint, since no WHOOP account is connected here.

Usage: python .github/scripts/check_mcpb.py whoop-mcp-0.2.0.mcpb
Needs uv on PATH and the packages in requirements.txt (for the MCP client).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIRST_START_TIMEOUT = 600  # uv downloads Python packages on the first start


def expected_files() -> set[str]:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    files = {
        "manifest.json",
        manifest["icon"],
        "pyproject.toml",
        "README.md",
        "LICENSE",
        manifest["server"]["entry_point"],
    }
    files |= {p.relative_to(ROOT).as_posix() for p in (ROOT / "whoop_mcp").glob("*.py")}
    files.add("whoop_mcp/py.typed")  # PEP 561 marker: the package ships type hints
    return files


def fill(value, variables: dict[str, str]):
    """Replace ${name} placeholders in strings, lists and dicts, as an MCPB host does."""
    if isinstance(value, str):
        for name, replacement in variables.items():
            value = value.replace("${" + name + "}", replacement)
        return value
    if isinstance(value, list):
        return [fill(item, variables) for item in value]
    if isinstance(value, dict):
        return {key: fill(item, variables) for key, item in value.items()}
    return value


async def launch(ext_dir: Path, whoop_home: str) -> tuple[set[str], object]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
    variables = {"__dirname": str(ext_dir)}
    for key, option in manifest.get("user_config", {}).items():
        variables[f"user_config.{key}"] = str(option.get("default", ""))
    config = fill(manifest["server"]["mcp_config"], variables)
    leftover = [v for v in [config["command"], *config["args"], *config["env"].values()] if "${" in v]
    if leftover:
        raise SystemExit(f"Placeholders left after filling: {leftover}")

    env = dict(os.environ, WHOOP_MCP_HOME=whoop_home, **config.get("env", {}))
    params = StdioServerParameters(command=config["command"], args=config["args"], env=env, cwd=whoop_home)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            result = await session.call_tool("get_profile", {})
            return {t.name for t in tools.tools}, result


def main(bundle: str) -> int:
    with zipfile.ZipFile(bundle) as archive:
        names = {n for n in archive.namelist() if not n.endswith("/")}
        packed_manifest = json.loads(archive.read("manifest.json"))
        expected = expected_files()
        if names != expected:
            print("Unexpected bundle contents.", file=sys.stderr)
            print("  extra:  ", sorted(names - expected), file=sys.stderr)
            print("  missing:", sorted(expected - names), file=sys.stderr)
            return 1
        if packed_manifest != json.loads((ROOT / "manifest.json").read_text(encoding="utf-8")):
            print("The packed manifest.json differs from the repository's.", file=sys.stderr)
            return 1
        print(f"Bundle contents OK: {len(names)} files.")

        with tempfile.TemporaryDirectory() as tmp:
            ext_dir = Path(tmp) / "extension folder"  # a space, like "Claude Extensions"
            archive.extractall(ext_dir)
            whoop_home = Path(tmp) / "whoop-home"
            whoop_home.mkdir()
            tool_names, result = asyncio.run(
                asyncio.wait_for(launch(ext_dir, str(whoop_home)), FIRST_START_TIMEOUT)
            )

    listed = {t["name"] for t in packed_manifest["tools"]}
    if tool_names != listed:
        print(f"Tools differ from the manifest: {sorted(tool_names ^ listed)}", file=sys.stderr)
        return 1
    text = result.content[0].text if result.content else ""
    if not result.isError or "whoop-mcp auth" not in text:
        print(f"Expected the sign-in hint, got: {text!r}", file=sys.stderr)
        return 1
    print(f"Bundle started with uv and listed {len(tool_names)} tools.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    raise SystemExit(main(sys.argv[1]))
