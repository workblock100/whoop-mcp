"""Check that the release metadata agrees, without publishing anything.

CI runs this on every pull request and push; the release workflow runs it again with the tag
before anything is uploaded. It checks that:

- pyproject.toml, whoop_mcp/__init__.py, server.json "version" and the PyPI package "version"
  in server.json are all the same (and equal the tag, when --tag is given);
- server.json lists the PyPI package under the name in pyproject.toml;
- the README, and the metadata of every file in --dist (which PyPI shows as the project
  description), carry the "mcp-name: <server name>" line that the MCP Registry looks for to
  verify PyPI ownership (https://modelcontextprotocol.io/registry/package-types).

Standard library only, Python 3.11+.
"""

import argparse
import json
import re
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Characters that may continue an MCP server name. The registry accepts the token only when the
# next character is not one of these, or when it starts an HTML comment close ("-->").
NAME_CHARS = re.compile(r"[A-Za-z0-9._/-]")


def has_mcp_name(text: str, server_name: str) -> bool:
    token = f"mcp-name: {server_name}"
    start = text.find(token)
    while start != -1:
        rest = text[start + len(token):]
        if not rest or not NAME_CHARS.match(rest) or rest.startswith(("-->", "--!>")):
            return True
        start = text.find(token, start + 1)
    return False


def dist_metadata(path: Path) -> str:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as wheel:
            name = next(n for n in wheel.namelist() if n.endswith(".dist-info/METADATA"))
            return wheel.read(name).decode("utf-8")
    with tarfile.open(path) as sdist:
        member = next(m for m in sdist.getmembers() if m.name.count("/") == 1 and m.name.endswith("/PKG-INFO"))
        return sdist.extractfile(member).read().decode("utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tag", help="release tag such as v0.2.0; every version must equal it")
    parser.add_argument("--dist", type=Path, help="directory of built wheels and sdists to check")
    args = parser.parse_args()

    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pyproject = config["project"]
    server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    init = (ROOT / "whoop_mcp" / "__init__.py").read_text(encoding="utf-8")
    # The PyPI description is built from this file by hatch-fancy-pypi-readme.
    readme_name = config["tool"]["hatch"]["metadata"]["hooks"]["fancy-pypi-readme"]["fragments"][0]["path"]
    readme = (ROOT / readme_name).read_text(encoding="utf-8")
    problems = []

    match = re.search(r'^__version__ = "([^"]+)"$', init, re.MULTILINE)
    versions = {
        "pyproject.toml version": pyproject["version"],
        "whoop_mcp/__init__.py __version__": match.group(1) if match else None,
        "server.json version": server.get("version"),
    }
    pypi = [p for p in server.get("packages", []) if p.get("registryType") == "pypi"]
    if len(pypi) != 1:
        problems.append(f"server.json should list exactly one pypi package, found {len(pypi)}")
    else:
        versions["server.json packages[pypi].version"] = pypi[0].get("version")
        if pypi[0].get("identifier") != pyproject["name"]:
            problems.append(
                f"server.json pypi identifier {pypi[0].get('identifier')!r} "
                f"is not the pyproject.toml name {pyproject['name']!r}"
            )
    if args.tag:
        versions["release tag"] = args.tag.removeprefix("v")
    if len(set(versions.values())) != 1:
        problems.append("versions differ: " + ", ".join(f"{k} = {v!r}" for k, v in versions.items()))

    name = server.get("name", "")
    if not has_mcp_name(readme, name):
        problems.append(f"{readme_name} has no 'mcp-name: {name}' line")
    if args.dist:
        files = sorted(args.dist.glob("*.whl")) + sorted(args.dist.glob("*.tar.gz"))
        if not files:
            problems.append(f"no wheel or sdist in {args.dist}")
        for path in files:
            if not has_mcp_name(dist_metadata(path), name):
                problems.append(f"{path.name} metadata has no 'mcp-name: {name}' line")

    for problem in problems:
        print(f"::error::{problem}")
    if not problems:
        print(f"OK: version {pyproject['version']}, mcp-name {name}, {len(versions)} versions agree")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
