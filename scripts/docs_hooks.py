"""MkDocs hooks for the documentation site (listed under `hooks:` in mkdocs.yml).

The site reuses the repository's own files instead of keeping copies:

1. Includes. A line `<!-- include: FILE -->` in a page under docs/ is replaced with FILE
   from the repository root. `<!-- include: FILE#Heading -->` takes only the section of FILE
   that starts at the first heading beginning with "Heading", up to the next heading of the
   same or a higher level. A missing file or heading stops the build.
2. Links. The docs link to the root files with paths that work on GitHub, for example
   `../../README.md#quickstart-about-5-minutes`, and included files link with paths
   relative to the repository root. Each link that leaves docs/ goes to the page of this
   site that includes that file or section, or else to the file on GitHub. A link to a
   path that doesn't exist is logged as a warning, so `mkdocs build --strict` fails on it.
"""
from __future__ import annotations

import logging
import posixpath
import re
from pathlib import Path

from markdown.extensions.toc import slugify
from mkdocs.exceptions import PluginError

log = logging.getLogger("mkdocs.hooks.docs_hooks")

GITHUB = "https://github.com/workblock100/whoop-mcp"
BRANCH = "main"

INCLUDE = re.compile(r"^<!-- include: (?P<file>[^#\s]+)(?:#(?P<heading>[^>]*?))? -->[ \t]*$", re.M)
# An inline link or image target: ](target) or ](target "title").
LINK = re.compile(r'(?P<open>\]\()(?P<target>[^()\s]+)(?P<close>(?:\s+"[^"]*")?\))')
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")

_root = Path(".")
_docs = "docs"
# Repository file -> [(site page that includes it, heading anchors it includes or None for all)]
_included: dict[str, list[tuple[str, set[str] | None]]] = {}


def _outside_fences(lines: list[str]):
    """Yield (index, line) for each line that isn't inside a fenced code block."""
    fence = None
    for index, line in enumerate(lines):
        match = FENCE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker
                continue
            if marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
                continue
        if fence is None:
            yield index, line


def _read(file: str) -> str:
    path = (_root / file).resolve()
    if _root not in path.parents or not path.is_file():
        raise PluginError(f"include: {file} is not a file in the repository")
    return path.read_text(encoding="utf-8")


def _section(text: str, heading: str, file: str) -> str:
    lines = text.splitlines()
    start = level = None
    for index, line in _outside_fences(lines):
        match = HEADING.match(line)
        if not match:
            continue
        if start is None:
            if match.group(2).startswith(heading):
                start, level = index, len(match.group(1))
        elif len(match.group(1)) <= level:
            return "\n".join(lines[start:index]).strip() + "\n"
    if start is None:
        raise PluginError(f"include: {file} has no heading that starts with {heading!r}")
    return "\n".join(lines[start:]).strip() + "\n"


def _anchors(text: str) -> set[str]:
    found = set()
    for _, line in _outside_fences(text.splitlines()):
        match = HEADING.match(line)
        if match:
            found.add(slugify(re.sub(r"[`*_]", "", match.group(2)), "-"))
    return found


def _relative(site_path: str, page_dir: str) -> str:
    return posixpath.relpath(site_path, page_dir or ".")


def _target(target: str, source: str, page_dir: str, every_link: bool) -> str:
    """Where a link in `source` (a repository path) should point from a page in `page_dir`."""
    if SCHEME.match(target) or target.startswith(("#", "/")):
        return target
    path, _, anchor = target.partition("#")
    suffix = f"#{anchor}" if anchor else ""
    repo_path = posixpath.normpath(posixpath.join(posixpath.dirname(source), path))
    if repo_path == ".." or repo_path.startswith("../"):
        log.warning(f"{source}: the link {target!r} points outside the repository")
        return target
    inside_docs = repo_path == _docs or repo_path.startswith(_docs + "/")
    if inside_docs and not every_link:
        return target  # MkDocs resolves and checks links between pages itself
    on_disk = _root / repo_path
    if not on_disk.exists():
        log.warning(f"{source}: the link {target!r} points to {repo_path}, which doesn't exist")
        return target
    if inside_docs:
        site_path = posixpath.relpath(repo_path, _docs)
        if on_disk.is_dir():
            index = next((n for n in ("index.md", "README.md") if (on_disk / n).is_file()), None)
            if index is None:
                return f"{GITHUB}/tree/{BRANCH}/{repo_path}"
            site_path = posixpath.join(site_path, index)
        return _relative(site_path, page_dir) + suffix
    for site_page, anchors in _included.get(repo_path, []):
        if anchors is None or anchor in anchors:
            return _relative(site_page, page_dir) + suffix
    kind = "tree" if on_disk.is_dir() else "blob"
    return f"{GITHUB}/{kind}/{BRANCH}/{repo_path}{suffix}"


def _rewrite(text: str, source: str, page_dir: str, every_link: bool) -> str:
    lines = text.split("\n")
    for index, line in _outside_fences(lines):
        lines[index] = LINK.sub(
            lambda m: m["open"] + _target(m["target"], source, page_dir, every_link) + m["close"],
            line,
        )
    return "\n".join(lines)


def on_config(config):
    global _root, _docs
    _root = Path(config["config_file_path"]).resolve().parent
    docs_dir = Path(config["docs_dir"]).resolve()
    _docs = docs_dir.relative_to(_root).as_posix()
    _included.clear()
    for page in sorted(docs_dir.rglob("*.md")):
        site_page = page.relative_to(docs_dir).as_posix()
        for match in INCLUDE.finditer(page.read_text(encoding="utf-8")):
            file, heading = match["file"], match["heading"]
            text = _read(file)
            anchors = None if heading is None else _anchors(_section(text, heading, file))
            _included.setdefault(posixpath.normpath(file), []).append((site_page, anchors))
    return config


def on_page_markdown(markdown, page, config, files):
    src_uri = page.file.src_uri
    page_dir = posixpath.dirname(src_uri)
    markdown = _rewrite(markdown, f"{_docs}/{src_uri}", page_dir, every_link=False)

    def include(match: re.Match) -> str:
        file, heading = posixpath.normpath(match["file"]), match["heading"]
        text = _read(file)
        if heading is not None:
            text = _section(text, heading, file)
        return _rewrite(text, file, page_dir, every_link=True)

    return INCLUDE.sub(include, markdown)
