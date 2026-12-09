#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["openai-agents>=0.26.2,<0.27", "mcp>=1.30,<2"]
# ///
"""Ask an OpenAI Agents SDK agent for a weekly summary from WHOOP MCP's demo mode.

Starts `whoop-mcp demo` (synthetic data, no WHOOP account) over stdio with the SDK's
MCPServerStdio, then asks an agent for a week-by-week summary and prints its answer.

    export OPENAI_API_KEY=...                                  # your key, never in a file here
    uv run examples/openai-agents/weekly_summary.py
    uv run examples/openai-agents/weekly_summary.py --weeks 8
    python examples/openai-agents/weekly_summary.py -- python -m whoop_mcp demo   # from a clone

`uv run` installs the packages listed above for that run. Without uv, run
`pip install "openai-agents>=0.26.2,<0.27" "mcp>=1.30,<2"`, then
`python examples/openai-agents/weekly_summary.py`.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

from agents import Agent, RunConfig, Runner
from agents.mcp import MCPServerStdio

# The command docs/demo.md uses. The first start downloads and builds the package.
SERVER = ["uvx", "--from", "git+https://github.com/workblock100/whoop-mcp", "whoop-mcp", "demo"]

INSTRUCTIONS = (
    "Answer from the WHOOP tools. Report the numbers they return without adding health or "
    "medical advice. If a tool result says it is sample data, say so."
)


async def run(command: list[str], weeks: int) -> None:
    # Pass your environment through, so uvx sees settings such as a proxy, but leave out the
    # OpenAI key: the server doesn't need it.
    env = {name: value for name, value in os.environ.items() if name != "OPENAI_API_KEY"}
    async with MCPServerStdio(
        name="whoop",
        params={"command": command[0], "args": command[1:], "env": env},
        cache_tools_list=True,  # the server's tools don't change while it runs
        client_session_timeout_seconds=60,  # room for the first start; the default is 5
    ) as server:
        agent = Agent(name="WHOOP weekly summary", instructions=INSTRUCTIONS, mcp_servers=[server])
        result = await Runner.run(
            agent,
            f"Call get_weekly_summary with weeks={weeks}. Show a week-by-week table of recovery, "
            "HRV, resting heart rate, hours asleep and average day strain, then say in two "
            "sentences how the weeks compare.",
            # Tracing is on by default and uploads each run to OpenAI's Traces dashboard. This
            # keeps the model's inputs and outputs and the tool results out of those traces.
            run_config=RunConfig(workflow_name="WHOOP weekly summary", trace_include_sensitive_data=False),
        )
    print(result.final_output)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--weeks", type=int, default=4, help="weeks to summarize, 1 to 26 (default 4)")
    parser.add_argument(
        "server", nargs="*", help="after --, the command that starts the server (default: uvx ... demo)"
    )
    args = parser.parse_args()
    if not os.environ.get("OPENAI_API_KEY"):
        print("Set OPENAI_API_KEY in your environment first.", file=sys.stderr)
        return 1
    asyncio.run(run(args.server or SERVER, args.weeks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
