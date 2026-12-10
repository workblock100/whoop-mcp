#!/usr/bin/env python3
"""Write docs/sample-session.md: a recorded MCP session with the demo server.

Starts `python -m whoop_mcp demo` over stdio with the official MCP Python SDK client, the
way an MCP client does, lists its tools, then makes the tool call a client would make for
each of three questions. The page shows each call and the JSON the server sent back, so
nothing on it is written by hand.

Demo mode serves made-up sample data for a fictional person. No WHOOP account, API call or
network connection is involved. The server's clock is fixed with WHOOP_MCP_DEMO_NOW (see
whoop_mcp/demo.py), so the same code always gives the same page.

Usage:
    python scripts/gen_sample_session.py          # rewrite docs/sample-session.md
    python scripts/gen_sample_session.py --check  # exit 1 if the committed page is out of date

Needs the packages in requirements.txt; the `mcp` package provides the client.
"""
from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, TextContent, Tool

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from whoop_mcp.demo import DEMO_NOW_ENV  # noqa: E402

PAGE = ROOT / "docs" / "sample-session.md"
SCRIPT_URL = "https://github.com/workblock100/whoop-mcp/blob/main/scripts/gen_sample_session.py"

# The moment the demo server treats as now: Sunday, November 29, 2026, 21:00 UTC, which is
# mid-afternoon for the fictional person (UTC-5), with that morning's recovery in.
NOW = "2026-11-29T21:00:00Z"

# (question, tool, arguments, why a client would make this call)
QUESTIONS: list[tuple[str, str, dict[str, Any], str]] = [
    (
        "How was my week?",
        "get_weekly_summary",
        {"weeks": 2},
        "A week-by-week table, two weeks long, so this week can be set against the one before.",
    ),
    (
        "Am I short on sleep?",
        "get_sleep_debt",
        {"nights": 7},
        "Sleep need next to hours asleep for each of the last seven nights.",
    ),
    (
        "Is today's HRV normal for me?",
        "get_baseline_check",
        {"baseline_days": 30},
        "This morning's recovery, HRV included, next to the 30 days before it.",
    ),
]


class SessionError(RuntimeError):
    pass


def texts(result: CallToolResult) -> list[str]:
    return [part.text for part in result.content if isinstance(part, TextContent)]


def result_json(name: str, result: CallToolResult) -> tuple[Any, str]:
    """The tool's JSON (the first text block) and the text block that follows it."""
    if result.isError:
        raise SessionError(f"{name} returned an error: {' '.join(texts(result))}")
    blocks = texts(result)
    if len(blocks) != 2:
        raise SessionError(f"{name}: expected a JSON block and a notice, got {len(blocks)} blocks")
    data = json.loads(blocks[0])
    if result.structuredContent is not None and result.structuredContent != data:
        raise SessionError(f"{name}: the text JSON and structuredContent differ")
    return data, blocks[1]


async def record() -> tuple[str | None, list[Tool], list[CallToolResult]]:
    """Run the demo server, list its tools and make each question's call."""
    with tempfile.TemporaryDirectory() as home:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "whoop_mcp", "demo"],
            # The SDK adds only a few basic variables (PATH, HOME and the like) to these.
            env={"PYTHONPATH": str(ROOT), "WHOOP_MCP_HOME": home, DEMO_NOW_ENV: NOW},
            cwd=ROOT,
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                listed = await session.list_tools()
                results = [await session.call_tool(name, args) for _, name, args, _ in QUESTIONS]
    return init.instructions, listed.tools, results


# --- Markdown ---------------------------------------------------------------------------


def cell(text: str) -> str:
    return text.replace("|", "\\|")


def fenced(language: str, text: str) -> list[str]:
    return [f"```{language}", text, "```"]


def quoted(text: str | None) -> str:
    return "\n".join(f"> {line}".rstrip() for line in (text or "").strip().splitlines())


def first_line(text: str | None) -> str:
    return (text or "").strip().splitlines()[0] if (text or "").strip() else ""


def read_only(tool: Tool) -> bool:
    return bool(tool.annotations and tool.annotations.readOnlyHint)


def read_only_count(listed: list[Tool]) -> str:
    count = sum(read_only(tool) for tool in listed)
    return "all" if count == len(listed) else str(count)


def render(instructions: str | None, listed: list[Tool], results: list[CallToolResult]) -> str:
    now = datetime.fromisoformat(NOW)
    when = f"{now:%H:%M} UTC on {now:%A}, {now:%B} {now.day}, {now.year}"
    out = [
        "<!-- Generated by scripts/gen_sample_session.py. Don't edit by hand: run "
        "`python scripts/gen_sample_session.py` instead. -->",
        "",
        "# Sample session",
        "",
        "**Sample data from a made-up account, not a real person.**",
        "",
        "This page is a recording of a real run of the server. "
        f"[`scripts/gen_sample_session.py`]({SCRIPT_URL}) uses the official MCP Python SDK "
        "client to start `python -m whoop_mcp demo` over stdio, as an MCP client does. It "
        "lists the tools, then makes the tool call a client would make for each of three "
        "questions. Every call and result below is copied from that run; none of it is "
        "written by hand.",
        "",
        "In [demo mode](demo.md) the server answers from built-in sample data for a fictional "
        "person. No WHOOP account, sign-in, API call or network connection is involved, and "
        "the numbers say nothing about anyone's health. WHOOP MCP is an independent project, "
        "not affiliated with or endorsed by WHOOP, Inc.",
        "",
        f"The server's clock is fixed at {when} with the `{DEMO_NOW_ENV}` environment "
        "variable, so every run gives the same page. CI runs the script on every pull request "
        "and push to `main` and fails if this page is out of date, so it follows the code.",
        "",
        "Your MCP client reads the JSON and answers in its own words. Which tool it picks, and "
        "with which arguments, is up to the client and its model; the calls here are typical "
        "ones.",
        "",
        "## What the server tells the client",
        "",
        "The `initialize` response carries these instructions, which the client passes to "
        "its model:",
        "",
        quoted(instructions),
        "",
        "## The tools it lists",
        "",
        f"`tools/list` returns {len(listed)} tools, {read_only_count(listed)} of them marked "
        "read-only (`readOnlyHint: true`). Each has a title: a short name that a client can "
        "show people in place of the tool's name.",
        "",
        "| Tool | Title | Read-only | What it does (first line of its description) |",
        "|---|---|---|---|",
    ]
    for tool in listed:
        out.append(f"| `{tool.name}` | {cell(tool.title or '')} | "
                   f"{'yes' if read_only(tool) else 'no'} | "
                   f"{cell(first_line(tool.description))} |")
    out.append("")

    notices = set()
    for (question, name, args, why), result in zip(QUESTIONS, results, strict=True):
        data, notice = result_json(name, result)
        notices.add(notice)
        out += [
            f"## \"{question}\"",
            "",
            f"{why} The client sends `tools/call` with:",
            "",
            *fenced("json", json.dumps({"name": name, "arguments": args})),
            "",
            "The server returns:",
            "",
            *fenced("json", json.dumps(data, indent=2, ensure_ascii=False)),
            "",
        ]
    if len(notices) != 1:
        raise SessionError(f"expected the same notice on every result, got {sorted(notices)}")
    out += [
        "## The notice on every result",
        "",
        "In demo mode every tool result also ends with a second text block, after the JSON:",
        "",
        quoted(notices.pop()),
        "",
    ]
    return "\n".join(out).rstrip("\n") + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="don't write; exit 1 if docs/sample-session.md is out of date")
    args = parser.parse_args()
    page = render(*asyncio.run(asyncio.wait_for(record(), 120)))
    rel = PAGE.relative_to(ROOT).as_posix()
    if args.check:
        current = PAGE.read_text(encoding="utf-8") if PAGE.exists() else ""
        if current == page:
            print(f"{rel} is up to date.")
            return 0
        sys.stdout.writelines(difflib.unified_diff(
            current.splitlines(keepends=True), page.splitlines(keepends=True),
            fromfile=f"{rel} (committed)", tofile=f"{rel} (generated)"))
        print(f"\n{rel} is out of date. Run: python scripts/gen_sample_session.py",
              file=sys.stderr)
        return 1
    PAGE.write_text(page, encoding="utf-8", newline="\n")
    print(f"Wrote {rel}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
