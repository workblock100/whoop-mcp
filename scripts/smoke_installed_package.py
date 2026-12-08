"""Install the built wheel and sdist into clean virtual environments and check they work.

The test suite imports whoop_mcp from the checkout, so it can't see a mistake in the package
itself: a module left out of the wheel, a dependency missing from pyproject.toml, or a console
script that points at the wrong function. This script checks what a user gets from PyPI:

1. every file under whoop_mcp/ in git is in each wheel and sdist in DIST;
2. each of them installs with pip into a new virtual environment, from a temporary folder;
3. inside that environment, with nothing from the checkout importable:
   - the installed package holds every one of those files and every module imports;
   - `whoop-mcp --version`, `mcp-whoop --version` and `python -m whoop_mcp --version` print
     the pyproject.toml version;
   - `whoop-mcp demo` answers the official MCP Python SDK client over stdio: initialize,
     tools/list, then get_weekly_summary and get_sleep_debt, each result ending with demo
     mode's sample-data notice (DEMO_NOTICE in whoop_mcp/demo.py).

Usage, after `python -m build`:

    python scripts/smoke_installed_package.py dist

Step 3 runs this file again with the environment's own Python (`--installed`, with -I, from an
empty folder). There it uses the `mcp` package that pip installed as a dependency; the first
run needs only the standard library (Python 3.11+). pip installs the newest dependencies that
pyproject.toml allows, as a user's install would, so this needs network access.

Any failure exits with status 1. A failure of the demo server prints the server's stderr.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import importlib.metadata
import importlib.util
import os
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import tomllib
import traceback
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "whoop_mcp"
CONSOLE_SCRIPTS = ("whoop-mcp", "mcp-whoop")
DEMO_CALLS = {"get_weekly_summary": {"weeks": 4}, "get_sleep_debt": {"nights": 7}}
COMMAND_TIMEOUT = 60  # seconds, for each `--version` run
SERVER_TIMEOUT = 90  # seconds, for the whole demo session
INSTALL_TIMEOUT = 600  # seconds, for each pip install
# Settings that would let the checkout, or a real WHOOP setup, leak into the installed copy.
DROPPED_ENV = ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE", "VIRTUAL_ENV",
               "TOKEN_STORE_PATH", "__PYVENV_LAUNCHER__")


def error(message: str) -> None:
    """One GitHub Actions error annotation (one line; details go on the lines after it)."""
    print(f"::error::{message}", flush=True)


def block(title: str, text: str) -> None:
    print(f"----- {title} -----\n{text.rstrip() or '(empty)'}\n----- end of {title} -----",
          flush=True)


def is_bytecode(name: str) -> bool:
    return "__pycache__" in PurePosixPath(name).parts or name.endswith((".pyc", ".pyo"))


def source_files() -> set[str]:
    """Every file under whoop_mcp/ that git tracks, as posix paths (on disk outside git)."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z", "--", PACKAGE], cwd=ROOT, capture_output=True, check=True
        ).stdout.decode()
        files = {name for name in out.split("\0") if name}
    except (OSError, subprocess.CalledProcessError):
        files = set()
    if not files:
        files = {p.relative_to(ROOT).as_posix() for p in (ROOT / PACKAGE).rglob("*") if p.is_file()}
    return {name for name in files if not is_bytecode(name)}


def archive_files(path: Path) -> set[str]:
    """The whoop_mcp/ files in a wheel, or in an sdist (whose files sit under name-version/)."""
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as wheel:
            names = wheel.namelist()
    else:
        with tarfile.open(path) as sdist:
            names = [m.name.split("/", 1)[1] for m in sdist.getmembers() if m.isfile() and "/" in m.name]
    return {name for name in names if name.startswith(f"{PACKAGE}/")}


def clean_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in DROPPED_ENV and not k.startswith("WHOOP_")}
    env["WHOOP_MCP_HOME"] = str(home)  # an empty config folder: no credentials, no tokens
    return env


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


# ---------------------------------------------------------------------------
# Outside: check the archives, make an environment for each, run the checks inside it.
# ---------------------------------------------------------------------------


def check_dist(dist: Path) -> int:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    name, version = project["name"], project["version"]
    expected = source_files()
    wheels, sdists = sorted(dist.glob("*.whl")), sorted(dist.glob("*.tar.gz"))
    failed: list[str] = []

    if f"{PACKAGE}/__init__.py" not in expected:
        error(f"found no {PACKAGE}/__init__.py under {ROOT}; run this from a checkout")
        return 1
    if not wheels or not sdists:
        error(f"{dist} should hold a wheel and an sdist; run `python -m build` first")
        return 1

    for path in wheels + sdists:
        missing = expected - archive_files(path)
        if missing:
            error(f"{path.name} is missing {len(missing)} of the {len(expected)} files under "
                  f"{PACKAGE}/ in git: {', '.join(sorted(missing))}")
            failed.append(path.name)
        else:
            print(f"OK {path.name}: all {len(expected)} files under {PACKAGE}/ are in it", flush=True)

    for path in wheels + sdists:
        if not install_and_check(path.resolve(), name, version, expected):
            failed.append(path.name)

    if failed:
        error(f"the built package failed the smoke test: {', '.join(sorted(set(failed)))}")
        return 1
    print(f"OK {name} {version}: the wheel and sdist install, and the installed server works",
          flush=True)
    return 0


def install_and_check(path: Path, name: str, version: str, expected: set[str]) -> bool:
    with tempfile.TemporaryDirectory(prefix="whoop-mcp-smoke-") as tmp:
        work = Path(tmp)
        venv, home, cwd = work / "venv", work / "home", work / "run"
        home.mkdir()
        cwd.mkdir()  # an empty folder to run everything from, so nothing nearby is importable
        env = clean_env(home)
        python = venv_python(venv)
        steps = [
            [sys.executable, "-m", "venv", str(venv)],
            [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
             str(path)],
        ]
        output = []
        for step in steps:
            try:
                result = subprocess.run(step, cwd=cwd, env=env, capture_output=True, text=True,
                                        timeout=INSTALL_TIMEOUT)
            except (OSError, subprocess.SubprocessError) as exc:
                error(f"{path.name} did not install into a new virtual environment: {exc}")
                return False
            output.append(result.stdout + result.stderr)
            if result.returncode != 0:
                error(f"{path.name} did not install into a new virtual environment: "
                      f"`{' '.join(step)}` exited {result.returncode}")
                block("installer output", "".join(output))
                return False
        print(f"::group::Installed {path.name} into a new virtual environment", flush=True)
        print("".join(output).rstrip(), flush=True)
        print("::endgroup::", flush=True)

        print(f"Checking the package installed from {path.name}", flush=True)
        command = [str(python), "-I", str(Path(__file__).resolve()), "--installed",
                   "--project", name, "--expect-version", version, "--files", *sorted(expected)]
        try:
            # Generous: the checks inside time out on their own well before this.
            result = subprocess.run(command, cwd=cwd, env=env, timeout=4 * SERVER_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as exc:
            error(f"the checks inside the environment for {path.name} did not finish: {exc}")
            return False
        if result.returncode != 0:
            error(f"the package installed from {path.name} failed the checks above")
            return False
        return True


# ---------------------------------------------------------------------------
# Inside: run with the environment's Python, from an empty folder, with -I.
# ---------------------------------------------------------------------------


def check_installed(project: str, version: str, files: list[str]) -> int:
    problems: list[str] = []

    spec = importlib.util.find_spec(PACKAGE)
    origin = Path(spec.origin).resolve() if spec and spec.origin else None
    site = {Path(sysconfig.get_path(key)).resolve() for key in ("purelib", "platlib")}
    if sys.prefix == sys.base_prefix:
        problems.append(f"{sys.executable} is not a virtual environment's Python")
    if origin is None or not any(origin.is_relative_to(path) for path in site):
        problems.append(f"{PACKAGE} imports from {origin}, not from this environment's "
                        f"site-packages ({', '.join(map(str, sorted(site)))})")
    if problems:  # every other check would test the wrong copy
        return report(problems)
    print(f"OK {PACKAGE} imports from {origin.parent}", flush=True)

    try:
        installed_version = importlib.metadata.version(project)
    except importlib.metadata.PackageNotFoundError:
        return report([f"no distribution named {project} is installed"])
    if installed_version != version:
        problems.append(f"installed {project} is version {installed_version}, "
                        f"pyproject.toml says {version}")
    installed = {str(f.as_posix()) for f in importlib.metadata.files(project) or []}
    missing = set(files) - installed
    if missing:
        problems.append(f"the installed package is missing {', '.join(sorted(missing))}")
    else:
        print(f"OK all {len(files)} files under {PACKAGE}/ are installed", flush=True)

    problems += import_every_module(installed)
    problems += check_versions(version)
    problems += check_demo_server()
    return report(problems)


def report(problems: list[str]) -> int:
    for problem in problems:
        error(problem)
    return 1 if problems else 0


def import_every_module(installed: set[str]) -> list[str]:
    """Import each installed module, so a dependency used by any of them must be installed."""
    problems = []
    modules = []
    for name in sorted(installed):
        path = PurePosixPath(name)
        if path.parts[0] != PACKAGE or path.suffix != ".py" or path.stem == "__main__":
            continue  # __main__ runs the CLI on import; `python -m whoop_mcp` tests it below
        parts = path.with_suffix("").parts
        modules.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    for module in modules:
        try:
            importlib.import_module(module)
        except Exception:
            problems.append(f"`import {module}` failed in the installed package")
            block(f"import {module}", traceback.format_exc())
    if not problems:
        print(f"OK all {len(modules)} modules import: {', '.join(modules)}", flush=True)
    return problems


def console_script(name: str) -> Path:
    return Path(sysconfig.get_path("scripts")) / (f"{name}.exe" if os.name == "nt" else name)


def check_versions(version: str) -> list[str]:
    problems = []
    commands = [[str(console_script(name)), "--version"] for name in CONSOLE_SCRIPTS]
    commands.append([sys.executable, "-I", "-m", PACKAGE, "--version"])
    for command in commands:
        shown = " ".join([Path(command[0]).name, *command[1:]])
        if not Path(command[0]).is_file():
            problems.append(f"the package installed no `{Path(command[0]).name}` command "
                            f"(looked for {command[0]})")
            continue
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=COMMAND_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as exc:
            problems.append(f"`{shown}` did not run: {exc}")
            continue
        output = result.stdout.strip()
        if result.returncode != 0 or not output or output.split()[-1] != version:
            problems.append(f"`{shown}` exited {result.returncode} and printed {output!r}, "
                            f"expected a line ending in {version}")
            block(f"{shown} stderr", result.stderr)
        else:
            print(f"OK `{shown}` printed {output!r}", flush=True)
    return problems


async def talk_to_demo(server: Path, env: dict[str, str], cwd: str, errlog: Any) -> Any:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=str(server), args=["demo"], env=env, cwd=cwd)
    async with stdio_client(params, errlog=errlog) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            listed = await session.list_tools()
            results = {name: await session.call_tool(name, args) for name, args in DEMO_CALLS.items()}
    return init, listed, results


def check_demo_server() -> list[str]:
    """Run `whoop-mcp demo` the way an MCP client does and check what it answers."""
    from whoop_mcp.demo import DEMO_NOTICE  # the installed copy's marker

    server = console_script("whoop-mcp")
    if not server.is_file():
        return []  # check_versions has reported it
    if "sample data" not in DEMO_NOTICE.lower() or "demo mode" not in DEMO_NOTICE.lower():
        return [f"whoop_mcp.demo.DEMO_NOTICE no longer says it is sample data: {DEMO_NOTICE!r}"]
    env = dict(os.environ)
    # Demo mode needs no network. Point every proxy at a closed port so any request fails.
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env[key] = "http://127.0.0.1:9"

    problems = []
    with tempfile.TemporaryFile("w+", encoding="utf-8") as errlog:
        try:
            init, listed, results = asyncio.run(
                asyncio.wait_for(talk_to_demo(server, env, os.getcwd(), errlog), SERVER_TIMEOUT)
            )
        except TimeoutError:
            problems.append(f"`whoop-mcp demo` did not finish initialize, tools/list and "
                            f"{len(DEMO_CALLS)} tool calls within {SERVER_TIMEOUT} s")
        except Exception:
            problems.append("talking to `whoop-mcp demo` over stdio failed")
            block("MCP client error", traceback.format_exc())
        else:
            problems += check_demo_answers(init, listed, results, DEMO_NOTICE)
        if problems:
            errlog.seek(0)
            block("whoop-mcp demo stderr", errlog.read())
    return problems


def check_demo_answers(init: Any, listed: Any, results: dict[str, Any], notice: str) -> list[str]:
    problems = []
    if not (init.instructions or "").startswith("DEMO MODE"):
        problems.append(f"initialize did not return demo mode's instructions: {init.instructions!r}")
    names = {tool.name for tool in listed.tools}
    for name in sorted(set(DEMO_CALLS) - names):
        problems.append(f"tools/list does not include {name} (it lists {', '.join(sorted(names))})")

    for name, result in results.items():
        texts = [part.text for part in result.content if part.type == "text"]
        if result.isError:
            problems.append(f"{name} returned an error: {' '.join(texts)}")
            continue
        last = result.content[-1] if result.content else None
        if last is None or last.type != "text" or last.text != notice:
            problems.append(f"{name}'s result does not end with the sample-data notice; its last "
                            f"text block is {texts[-1] if texts else None!r}")
        data = result.structuredContent or {}
        if name == "get_weekly_summary" and len(data.get("rows") or []) != DEMO_CALLS[name]["weeks"]:
            problems.append(f"get_weekly_summary returned {len(data.get('rows') or [])} rows, "
                            f"expected {DEMO_CALLS[name]['weeks']}")
        if name == "get_sleep_debt" and not data.get("nights_with_data"):
            problems.append(f"get_sleep_debt found no nights of sample data: {data!r}"[:500])

    if not problems:
        print(f"OK `whoop-mcp demo` over stdio: initialize, tools/list ({len(names)} tools), and "
              f"{' and '.join(DEMO_CALLS)} each marked as sample data", flush=True)
    return problems


def main() -> int:
    sys.stdout.reconfigure(line_buffering=True)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dist", nargs="?", type=Path, help="folder holding the built wheel and sdist")
    # Used when this file runs itself inside each new environment.
    parser.add_argument("--installed", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--project", help=argparse.SUPPRESS)
    parser.add_argument("--expect-version", help=argparse.SUPPRESS)
    parser.add_argument("--files", nargs="*", default=[], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.installed:
        if not args.project or not args.expect_version:
            parser.error("--installed needs --project and --expect-version")
        return check_installed(args.project, args.expect_version, args.files)
    if args.dist is None:
        parser.error("give the folder that holds the built wheel and sdist, such as dist")
    return check_dist(args.dist)


if __name__ == "__main__":
    sys.exit(main())
