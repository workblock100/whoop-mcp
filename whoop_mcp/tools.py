"""The MCP tools. Shared by local (stdio) mode and hosted (HTTP) mode."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .client import WhoopAuthError, WhoopClient
from .summary import build_trends

INSTRUCTIONS = (
    "Read-only WHOOP biometric data: recovery, sleep, workouts, strain, HRV. "
    "All times are UTC. List tools return one page of up to 25 records plus a next_token; "
    "pass next_token back to get older records. For questions about patterns over weeks, "
    "prefer get_trends, which pages through the window and returns averages and direction."
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True)

RECOVERY = "/developer/v2/recovery"
SLEEP = "/developer/v2/activity/sleep"
WORKOUT = "/developer/v2/activity/workout"
CYCLE = "/developer/v2/cycle"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def window(days: int) -> tuple[str, str]:
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=max(1, days))
    return _iso(start), _iso(end)


def register_tools(mcp: FastMCP, whoop: WhoopClient) -> None:
    """Attach every WHOOP tool to the given FastMCP server."""

    @mcp.tool(annotations=READ_ONLY)
    async def get_profile() -> dict[str, Any]:
        """Get the authenticated user's basic WHOOP profile (name, email, user id)."""
        return await whoop.request("/developer/v2/user/profile/basic")

    @mcp.tool(annotations=READ_ONLY)
    async def get_body_measurements() -> dict[str, Any]:
        """Get the user's body measurements: height (m), weight (kg), max heart rate."""
        return await whoop.request("/developer/v2/user/measurement/body")

    @mcp.tool(annotations=READ_ONLY)
    async def get_recent_recovery(
        days: int = 7, limit: int = 25, next_token: str | None = None
    ) -> dict[str, Any]:
        """Get recovery records from the last N days, newest first.

        Each record includes recovery_score (0-100), resting_heart_rate, hrv_rmssd_milli,
        spo2_percentage, skin_temp_celsius, and the cycle it belongs to.

        Args:
            days: How many days back to fetch. Default 7.
            limit: Records per page (WHOOP max is 25). Default 25.
            next_token: Token from a previous call's next_token, to get the next page.
        """
        start, end = window(days)
        return await whoop.page(RECOVERY, start, end, limit, next_token)

    @mcp.tool(annotations=READ_ONLY)
    async def get_recent_sleep(
        days: int = 7, limit: int = 25, next_token: str | None = None
    ) -> dict[str, Any]:
        """Get sleep activities (nights and naps) from the last N days, newest first.

        Includes sleep stages (light, deep/SWS, REM, awake), sleep_performance_percentage,
        sleep_efficiency_percentage, respiratory_rate, sleep_consistency_percentage.

        Args:
            days: How many days back. Default 7.
            limit: Records per page (WHOOP max 25). Default 25.
            next_token: Token from a previous call's next_token, to get the next page.
        """
        start, end = window(days)
        return await whoop.page(SLEEP, start, end, limit, next_token)

    @mcp.tool(annotations=READ_ONLY)
    async def get_recent_workouts(
        days: int = 14, limit: int = 25, next_token: str | None = None
    ) -> dict[str, Any]:
        """Get workouts from the last N days, newest first.

        Includes sport_name, strain (0-21), average_heart_rate, max_heart_rate,
        distance_meter, kilojoule, percent_recorded, zone_durations (HR zones).

        Args:
            days: How many days back. Default 14.
            limit: Records per page (WHOOP max 25). Default 25.
            next_token: Token from a previous call's next_token, to get the next page.
        """
        start, end = window(days)
        return await whoop.page(WORKOUT, start, end, limit, next_token)

    @mcp.tool(annotations=READ_ONLY)
    async def get_recent_cycles(
        days: int = 7, limit: int = 25, next_token: str | None = None
    ) -> dict[str, Any]:
        """Get physiological cycles (WHOOP's ~24h day) from the last N days, newest first.

        Each cycle has strain (0-21), kilojoule, average_heart_rate, max_heart_rate.
        Use the cycle id with get_recovery_for_cycle to get that day's recovery.

        Args:
            days: How many days back. Default 7.
            limit: Records per page (WHOOP max 25). Default 25.
            next_token: Token from a previous call's next_token, to get the next page.
        """
        start, end = window(days)
        return await whoop.page(CYCLE, start, end, limit, next_token)

    @mcp.tool(annotations=READ_ONLY)
    async def get_trends(days: int = 30) -> dict[str, Any]:
        """Summarize the last N days: averages, ranges and direction of change.

        Covers recovery score, HRV, resting heart rate, green/yellow/red recovery days,
        hours asleep, sleep performance, efficiency, consistency, respiratory rate,
        day strain, and workout count and strain by sport. Pages through the whole
        window, so it answers "how has my sleep been this month?" in one call.

        Args:
            days: How many days back, 1 to 90. Default 30.
        """
        days = max(1, min(days, 90))
        start, end = window(days)
        cap = days * 3 + 10
        return build_trends(
            days,
            recovery=await whoop.collect(RECOVERY, start, end, cap),
            sleep=await whoop.collect(SLEEP, start, end, cap),
            cycles=await whoop.collect(CYCLE, start, end, cap),
            workouts=await whoop.collect(WORKOUT, start, end, cap),
        )

    @mcp.tool(annotations=READ_ONLY)
    async def get_recovery_for_cycle(cycle_id: int) -> dict[str, Any]:
        """Get the recovery record tied to a specific cycle id."""
        return await whoop.request(f"{CYCLE}/{cycle_id}/recovery")

    @mcp.tool(annotations=READ_ONLY)
    async def get_workout(workout_id: str) -> dict[str, Any]:
        """Get full detail for a single workout by id (UUID)."""
        return await whoop.request(f"{WORKOUT}/{workout_id}")

    @mcp.tool(annotations=READ_ONLY)
    async def get_sleep(sleep_id: str) -> dict[str, Any]:
        """Get full detail for a single sleep activity by id (UUID)."""
        return await whoop.request(f"{SLEEP}/{sleep_id}")

    @mcp.tool(annotations=READ_ONLY)
    async def get_cycle(cycle_id: int) -> dict[str, Any]:
        """Get full detail for a single cycle by id."""
        return await whoop.request(f"{CYCLE}/{cycle_id}")

    @mcp.tool(annotations=READ_ONLY)
    async def get_today() -> dict[str, Any]:
        """Snapshot of today: current cycle (strain so far), latest recovery, last sleep.

        Useful as a single 'how am I doing today' lookup.
        """
        start, end = window(2)
        out: dict[str, Any] = {}
        for key, path in (
            ("current_cycle", CYCLE),
            ("latest_recovery", RECOVERY),
            ("last_sleep", SLEEP),
        ):
            try:
                data = await whoop.page(path, start, end, 5)
                records = data.get("records", [])
                out[key] = records[0] if records else None
            except WhoopAuthError as exc:
                out[f"{key}_error"] = str(exc)
        return out
