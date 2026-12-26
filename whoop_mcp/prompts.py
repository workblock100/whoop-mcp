"""Reusable MCP prompts. Fetching a prompt returns instructions without reading WHOOP."""
from __future__ import annotations

from ._sdk import Server

WEEKLY_CHECK_IN = """\
Use only the read-only tools of the WHOOP server that supplied this prompt.
Keep the report in this chat. Omit identifiers and never display pagination tokens.

1. Call get_trends(days=7) and get_trends(days=28). Show both averages in a small
   table for recovery score (%), HRV (ms), resting heart rate (bpm), hours asleep
   and day strain. Compare the two avg fields. The change field compares halves
   of a single window. The 28-day baseline includes the last 7 days.
2. List the week's workouts by date, sport and strain using get_recent_workouts(days=7).
   Follow each new next_token with the same days setting. Label times as UTC.
3. Sum up what was higher, lower or unchanged in plain language. Flag gaps using
   days_with_data. Mark missing values or failed calls as unavailable and never
   fill them in. Do not infer causes, diagnose or give medical advice."""


def register_prompts(mcp: Server, *, demo: bool = False) -> None:
    """Offer the weekly comparison in local, hosted and sample-data sessions."""
    title = "Weekly WHOOP check-in"
    message = WEEKLY_CHECK_IN
    if demo:
        title += " (sample data)"
        message = (
            "Use whoop-demo only. Label this report as fictional sample data. "
            "Never fetch real account data.\n\n" + message
        )

    @mcp.prompt(
        title=title,
        description="Compare 7-day and 28-day averages and list the week's workouts.",
    )
    def weekly_check_in() -> str:
        return message
