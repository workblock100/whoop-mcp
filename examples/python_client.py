#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=1.30,<2"]
# ///
"""Use WHOOP MCP from Python with the official MCP SDK.

Starts the server over stdio the way an MCP client does, lists its tools, then calls
get_weekly_summary and prints one row per week.

    uv run examples/python_client.py               # your data; run `whoop-mcp auth` first
    uv run examples/python_client.py --weeks 8
    uv run examples/python_client.py --demo        # synthetic data, no WHOOP account
    uv run examples/python_client.py -- python -m whoop_mcp   # a server from a clone

`uv run` installs the `mcp` package from the block above. Without uv, run
`pip install "mcp>=1.30,<2"`, then `python examples/python_client.py`.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# The command the client configs in this folder use.
SERVER = ["uvx", "--from", "git+https://github.com/workblock100/whoop-mcp", "whoop-mcp"]

COLUMNS = [  # (heading, key in each row of get_weekly_summary)
    ("Week of", "week_start"),
    ("Days", "days_with_data"),
    ("Recovery %", "avg_recovery_score"),
    ("HRV ms", "avg_hrv_rmssd_milli"),
    ("RHR bpm", "avg_resting_heart_rate"),
    ("Asleep h", "avg_hours_asleep"),
    ("Sleep perf %", "avg_sleep_performance_percentage"),
    ("Avg strain", "avg_day_strain"),
    ("Workouts", "workout_count"),
]


def print_table(rows: list[dict]) -> None:
    lines = [[heading for heading, _ in COLUMNS]]
    lines += [["-" if row.get(key) is None else str(row[key]) for _, key in COLUMNS] for row in rows]
    widths = [max(len(line[i]) for line in lines) for i in range(len(COLUMNS))]
    for n, line in enumerate(lines):
        # Left-align the week, right-align the numbers.
        cells = [line[0].ljust(widths[0])] + [c.rjust(w) for c, w in zip(line[1:], widths[1:], strict=False)]
        print("  ".join(cells))
        if n == 0:
            print("  ".join("-" * w for w in widths))


async def run(command: list[str], weeks: int) -> int:
    # Pass your environment through so the server finds the same config folder that
    # `whoop-mcp auth` wrote to. By default the SDK passes only a few variables.
    params = StdioServerParameters(command=command[0], args=command[1:], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            print(f"{len(tools)} tools: " + ", ".join(sorted(tool.name for tool in tools)))
            result = await session.call_tool("get_weekly_summary", {"weeks": weeks})

    if result.isError:
        message = " ".join(part.text for part in result.content if part.type == "text")
        print(f"get_weekly_summary failed: {message}", file=sys.stderr)
        return 1
    # Tools return structured output. The same JSON is also in the text content.
    summary = result.structuredContent or json.loads(result.content[0].text)
    print()
    print_table(summary["rows"])
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--weeks", type=int, default=4, help="weeks to show, 1 to 26 (default 4)")
    # `whoop-mcp demo` serves synthetic data, so no WHOOP account or sign-in is needed.
    # It needs a whoop-mcp version with demo mode; without it the server exits with a usage error.
    parser.add_argument("--demo", action="store_true", help="start `whoop-mcp demo` instead (needs demo mode)")
    parser.add_argument(
        "server", nargs="*", help="after --, the command that starts the server (default: the uvx command)"
    )
    args = parser.parse_args()
    command = args.server or SERVER
    if args.demo:
        command = [*command, "demo"]
    return asyncio.run(run(command, args.weeks))


if __name__ == "__main__":
    sys.exit(main())
