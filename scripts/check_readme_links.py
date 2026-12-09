"""Check that the PyPI description of each built wheel and sdist has no relative links.

PyPI shows the description from a package's metadata. README.md links to docs/, examples/ and
LICENSE with relative paths, which work on GitHub but not on pypi.org, so pyproject.toml builds
the description from README.md with hatch-fancy-pypi-readme, whose substitutions make those
links absolute. This script reads the description of every wheel and sdist in DIST and fails if:

- a Markdown link or image, a link reference definition, or an HTML href or src still has a
  relative target: one with no scheme (such as https:) that isn't a #fragment;
- a link into this repository on main names a file or folder that isn't in the checkout;
- the description is missing or isn't Markdown.

Code blocks and code spans are skipped, since Markdown shows them as text.

Usage, after `python -m build`:

    python scripts/check_readme_links.py dist

Standard library only, Python 3.11+.
"""
from __future__ import annotations

import argparse
import email
import re
import sys
import tarfile
import zipfile
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
REPO_PREFIXES = (
    "https://github.com/workblock100/whoop-mcp/blob/main/",
    "https://github.com/workblock100/whoop-mcp/tree/main/",
    "https://raw.githubusercontent.com/workblock100/whoop-mcp/main/",
)
FENCED_CODE = re.compile(r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1", re.MULTILINE | re.DOTALL)
CODE_SPAN = re.compile(r"(`+).+?\1")
TARGETS = (
    re.compile(r"\]\(\s*(<[^>]*>|[^)\s]*)"),  # [text](target) and ![alt](target)
    re.compile(r"^ {0,3}\[[^\]]+\]:\s*(<[^>]*>|\S+)", re.MULTILINE),  # [label]: target
    re.compile(r"""\b(?:href|src)\s*=\s*["']([^"']*)["']""", re.IGNORECASE),  # HTML
)
SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")


def description(path: Path) -> tuple[str | None, str]:
    """The Description-Content-Type and the description in a wheel's or sdist's metadata."""
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as wheel:
            name = next(n for n in wheel.namelist() if n.endswith(".dist-info/METADATA"))
            text = wheel.read(name).decode("utf-8")
    else:
        with tarfile.open(path) as sdist:
            member = next(m for m in sdist.getmembers() if m.name.count("/") == 1 and m.name.endswith("/PKG-INFO"))
            text = sdist.extractfile(member).read().decode("utf-8")
    metadata = email.message_from_string(text)
    return metadata["Description-Content-Type"], metadata.get_payload()


def link_problems(markdown: str) -> tuple[list[str], int]:
    """Problems with the link targets in markdown, and how many targets it has."""
    prose = CODE_SPAN.sub("", FENCED_CODE.sub("", markdown))
    targets = [m.group(1).strip("<>") for pattern in TARGETS for m in pattern.finditer(prose)]
    problems = []
    for target in targets:
        if not target or target.startswith(("#", "//")):
            continue
        if not SCHEME.match(target):
            problems.append(f"relative link {target!r}")
            continue
        prefix = next((p for p in REPO_PREFIXES if target.startswith(p)), None)
        if prefix:
            path = unquote(re.split(r"[?#]", target[len(prefix):])[0])
            if not (ROOT / path).exists():
                problems.append(f"{target!r} names {path!r}, which isn't in the repository")
    return problems, len(targets)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dist", type=Path, help="directory of built wheels and sdists to check")
    args = parser.parse_args()

    files = sorted(args.dist.glob("*.whl")) + sorted(args.dist.glob("*.tar.gz"))
    if not files:
        print(f"::error::no wheel or sdist in {args.dist}")
        return 1
    failed = False
    for path in files:
        content_type, text = description(path)
        if not text or not text.strip():
            problems, count = ["the metadata has no description"], 0
        elif not (content_type or "").startswith("text/markdown"):
            problems, count = [f"the description is {content_type!r}, not text/markdown"], 0
        else:
            problems, count = link_problems(text)
        for problem in problems:
            print(f"::error::{path.name}: {problem}")
        if problems:
            failed = True
        else:
            print(f"OK: {path.name}: {count} link targets in the description, none relative")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
