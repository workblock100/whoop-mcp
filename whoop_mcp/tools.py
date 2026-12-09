"""The MCP tools. Shared by local (stdio) mode and hosted (HTTP) mode."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .client import WhoopAuthError, WhoopClient
from .schemas import (
    BaselineOutput,
    SleepDebtOutput,
    SleepStagesOutput,
    SleepTimingOutput,
    StrainOutput,
    TodayOutput,
    TrendsOutput,
    WeeklyOutput,
    WorkoutBreakdownOutput,
)
from .summary import (
    build_baseline_check,
    build_sleep_debt,
    build_sleep_stages,
    build_sleep_timing,
    build_strain_vs_next_night,
    build_trends,
    build_weekly_summary,
    build_workout_breakdown,
    week_starts,
)

INSTRUCTIONS = (
    "Read-only WHOOP biometric data: recovery, sleep, workouts, strain, HRV. "
    "All times are UTC, except local clock times and dates from get_sleep_timing, get_sleep_debt "
    "and get_sleep_stages. List tools return one page of up to 25 records plus a next_token; "
    "pass next_token back to get older records. For questions about patterns over weeks, "
    "prefer get_trends, which pages through the window and returns averages and direction. "
    "Use get_weekly_summary for a week-by-week table, and get_strain_vs_next_night to see "
    "how sleep and recovery after high-strain days compare with other days. "
    "get_sleep_debt compares sleep need with hours asleep, get_baseline_check compares the "
    "latest recovery with the user's own recent baseline, and get_sleep_timing shows how "
    "regular sleep start and end times are. get_workout_breakdown totals workouts by sport: "
    "time, strain, kilojoules and minutes in each heart rate zone. get_sleep_stages shows "
    "minutes and shares of time in bed in light, deep, REM and awake, night by night."
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)

RECOVERY = "/developer/v2/recovery"
SLEEP = "/developer/v2/activity/sleep"
WORKOUT = "/developer/v2/activity/workout"
CYCLE = "/developer/v2/cycle"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _check_days(days: int, maximum: int | None = None) -> int:
    """Return ``days`` if it is allowed, else raise a message the model can act on."""
    if days < 1:
        raise ValueError(f"days must be at least 1; got {days}")
    if maximum is not None and days > maximum:
        raise ValueError(
            f"get_trends covers at most {maximum} days; got {days}. "
            f"Use {maximum}, or page older records with get_recent_* and next_token."
        )
    return days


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
            days: How many days back to fetch, 1 or more. Default 7.
            limit: Records per page (WHOOP max is 25). Default 25.
            next_token: Token from a previous call's next_token, to get the next page.
        """
        start, end = window(_check_days(days))
        return await whoop.page(RECOVERY, start, end, limit, next_token)

    @mcp.tool(annotations=READ_ONLY)
    async def get_recent_sleep(
        days: int = 7, limit: int = 25, next_token: str | None = None
    ) -> dict[str, Any]:
        """Get sleep activities (nights and naps) from the last N days, newest first.

        Includes sleep stages (light, deep/SWS, REM, awake), sleep_performance_percentage,
        sleep_efficiency_percentage, respiratory_rate, sleep_consistency_percentage.

        Args:
            days: How many days back, 1 or more. Default 7.
            limit: Records per page (WHOOP max 25). Default 25.
            next_token: Token from a previous call's next_token, to get the next page.
        """
        start, end = window(_check_days(days))
        return await whoop.page(SLEEP, start, end, limit, next_token)

    @mcp.tool(annotations=READ_ONLY)
    async def get_recent_workouts(
        days: int = 14, limit: int = 25, next_token: str | None = None
    ) -> dict[str, Any]:
        """Get workouts from the last N days, newest first.

        Includes sport_name, strain (0-21), average_heart_rate, max_heart_rate,
        distance_meter, kilojoule, percent_recorded, zone_durations (HR zones).

        Args:
            days: How many days back, 1 or more. Default 14.
            limit: Records per page (WHOOP max 25). Default 25.
            next_token: Token from a previous call's next_token, to get the next page.
        """
        start, end = window(_check_days(days))
        return await whoop.page(WORKOUT, start, end, limit, next_token)

    @mcp.tool(annotations=READ_ONLY)
    async def get_recent_cycles(
        days: int = 7, limit: int = 25, next_token: str | None = None
    ) -> dict[str, Any]:
        """Get physiological cycles (WHOOP's ~24h day) from the last N days, newest first.

        Each cycle has strain (0-21), kilojoule, average_heart_rate, max_heart_rate.
        Use the cycle id with get_recovery_for_cycle to get that day's recovery.

        Args:
            days: How many days back, 1 or more. Default 7.
            limit: Records per page (WHOOP max 25). Default 25.
            next_token: Token from a previous call's next_token, to get the next page.
        """
        start, end = window(_check_days(days))
        return await whoop.page(CYCLE, start, end, limit, next_token)

    @mcp.tool(annotations=READ_ONLY)
    async def get_trends(days: int = 30) -> TrendsOutput:
        """Summarize the last N days: averages, ranges and direction of change.

        Covers recovery score, HRV, resting heart rate, green/yellow/red recovery days,
        hours asleep, sleep performance, efficiency, consistency, respiratory rate,
        day strain, workout strain, and workout count by sport. Pages through the whole
        window, so it answers "how has my sleep been this month?" in one call.

        Args:
            days: How many days back, 1 to 90. Default 30.
        """
        days = _check_days(days, 90)
        start, end = window(days)
        cap = days * 3 + 10
        return TrendsOutput.model_validate(
            build_trends(
                days,
                recovery=await whoop.collect(RECOVERY, start, end, cap),
                sleep=await whoop.collect(SLEEP, start, end, cap),
                cycles=await whoop.collect(CYCLE, start, end, cap),
                workouts=await whoop.collect(WORKOUT, start, end, cap),
            )
        )

    @mcp.tool(annotations=READ_ONLY)
    async def get_strain_vs_next_night(days: int = 60) -> StrainOutput:
        """Does a hard day change the following night and next morning?

        Pairs each scored day's strain with the main sleep that followed it (naps left
        out) and the next morning's recovery, then compares high-strain days with the
        rest: day count, average strain, next-night hours asleep and sleep performance,
        and next-morning recovery score and HRV, plus the difference between the groups.

        High strain means the top third of paired days by day strain. With fewer than 6
        paired days it means a day strain of 14 or more. Each group needs at least 4
        paired days, or the result is a message instead of numbers. This is a
        correlation over the user's own data, not a cause, and not medical advice.

        Args:
            days: How many days back, 1 to 90. Default 60.
        """
        days = max(1, min(days, 90))
        start, end = window(days)
        cap = days * 3 + 10
        return StrainOutput.model_validate(
            build_strain_vs_next_night(
                days,
                cycles=await whoop.collect(CYCLE, start, end, cap),
                sleep=await whoop.collect(SLEEP, start, end, cap),
                recovery=await whoop.collect(RECOVERY, start, end, cap),
            )
        )

    @mcp.tool(annotations=READ_ONLY)
    async def get_weekly_summary(weeks: int = 8) -> WeeklyOutput:
        """Week-by-week summary: one row per ISO week (Monday start, UTC), oldest first.

        Each row has the week's start date, how many days had data, average recovery
        score, HRV, resting heart rate, hours asleep and sleep performance, average and
        total day strain, and workout count. The newest row is the current week so far.

        Args:
            weeks: How many weeks, including the current one, 1 to 26. Default 8.
        """
        weeks = max(1, min(weeks, 26))
        now = datetime.now(timezone.utc)
        mondays = week_starts(weeks, now.date())
        first = datetime.combine(mondays[0], time.min, tzinfo=timezone.utc)
        start, end = _iso(first), _iso(now)
        cap = ((now - first).days + 1) * 3 + 10
        return WeeklyOutput.model_validate(
            build_weekly_summary(
                recovery=await whoop.collect(RECOVERY, start, end, cap),
                sleep=await whoop.collect(SLEEP, start, end, cap),
                cycles=await whoop.collect(CYCLE, start, end, cap),
                workouts=await whoop.collect(WORKOUT, start, end, cap),
                starts=mondays,
            )
        )

    @mcp.tool(annotations=READ_ONLY)
    async def get_sleep_debt(nights: int = 14) -> SleepDebtOutput:
        """Sleep need versus sleep actually got, night by night, in hours.

        For each of the newest N main sleeps (naps left out): hours asleep (light + deep
        + REM), WHOOP's full sleep need for that night (baseline plus sleep debt carried
        over from earlier nights and recent strain, minus recent naps) and the shortfall
        against it, the need without the sleep-debt part and the shortfall against that
        (positive means too little), and sleep performance (%). total_hours_short adds up
        the shortfalls without debt, so each missed hour counts once; the shortfall
        against WHOOP's full need is per night only, because its debt part repeats
        earlier nights. Also averages, nights that met WHOOP's need, the debt WHOOP
        carried in before the first night, and the newest night's need split into parts.

        Args:
            nights: How many of the most recent nights, 1 to 90. Default 14.
        """
        nights = max(1, min(nights, 90))
        start, end = window(nights + 1)
        sleep = await whoop.collect(SLEEP, start, end, nights * 3 + 10)
        return SleepDebtOutput.model_validate(build_sleep_debt(nights, sleep=sleep))

    @mcp.tool(annotations=READ_ONLY)
    async def get_baseline_check(baseline_days: int = 30) -> BaselineOutput:
        """Compare the latest recovery with the user's own recent baseline.

        Takes the newest scored recovery (usually this morning's) and compares recovery
        score (%), HRV (hrv_rmssd_milli, ms), resting heart rate (bpm), SpO2 (%) and skin
        temperature (degrees C) with the scored recoveries from the baseline_days before
        it: baseline average and standard deviation, usual range (average +/- 1.5 SD),
        SDs from the average, and status above, below or within the usual range. The SD
        used is at least a small minimum per metric (min_sd: recovery 3 points, HRV 2 ms,
        resting HR 1 bpm, SpO2 0.5 points, skin temperature 0.1 degrees C), so a tiny
        change after near-identical days is not flagged. A metric needs 7 baseline days,
        or its status is not_enough_history. If WHOOP marks the latest recovery as
        calibrating, caveat says the comparison is rough. A comparison with the user's
        own history, not a medical alert or diagnosis.

        Args:
            baseline_days: Days of history before the latest recovery, 7 to 90. Default 30.
        """
        baseline_days = max(7, min(baseline_days, 90))
        # A week of slack so the baseline is still full when the newest recovery is not today's.
        start, end = window(baseline_days + 7)
        recovery = await whoop.collect(RECOVERY, start, end, (baseline_days + 7) * 3 + 10)
        result = build_baseline_check(baseline_days, recovery=recovery)
        return BaselineOutput.model_validate(result)

    @mcp.tool(annotations=READ_ONLY)
    async def get_sleep_timing(nights: int = 14) -> SleepTimingOutput:
        """How regular are sleep start and wake times? Local clock times, newest N nights.

        For the newest N main sleeps (naps left out): each night's sleep start and end
        as local HH:MM (from the record's timezone_offset), and for start and end the
        average clock time, spread (standard deviation, minutes), earliest, latest and
        range (minutes). Times either side of midnight average correctly. Needs at least
        5 nights, or the result is a message instead of numbers.

        Args:
            nights: How many of the most recent nights, 5 to 90. Default 14.
        """
        nights = max(5, min(nights, 90))
        start, end = window(nights + 1)
        sleep = await whoop.collect(SLEEP, start, end, nights * 3 + 10)
        return SleepTimingOutput.model_validate(build_sleep_timing(nights, sleep=sleep))

    @mcp.tool(annotations=READ_ONLY)
    async def get_workout_breakdown(days: int = 30) -> WorkoutBreakdownOutput:
        """Workouts by sport over the last N days: count, time, strain, kilojoules, HR zones.

        For each sport and for all sports together: workout count, total and average
        duration in minutes, total and average workout strain (0-21 per workout), total
        kilojoules, and minutes in each heart rate zone (zone_zero to zone_five). Pages
        through the whole window. Unscored workouts are left out and counted in
        unscored_skipped.

        Args:
            days: How many days back, 1 to 90. Default 30.
        """
        days = max(1, min(days, 90))
        start, end = window(days)
        workouts = await whoop.collect(WORKOUT, start, end, days * 3 + 10)
        return WorkoutBreakdownOutput.model_validate(
            build_workout_breakdown(days, workouts=workouts)
        )

    @mcp.tool(annotations=READ_ONLY)
    async def get_sleep_stages(nights: int = 14) -> SleepStagesOutput:
        """Time in each sleep stage (light, deep, REM, awake) per night and on average.

        For the newest N main sleeps: minutes in bed, minutes of light sleep, deep sleep
        (WHOOP's slow wave sleep, SWS), REM sleep and time awake, each stage's share of time
        in bed (%), WHOOP's sleep cycle and disturbance counts, and sleep efficiency (%).
        average covers the nights with stage totals. Naps are left out and counted in
        naps_left_out, unscored sleeps in unscored_skipped. woke_on is the local date each
        sleep ended.

        Args:
            nights: How many of the most recent nights, 1 to 90. Default 14.
        """
        if not 1 <= nights <= 90:
            raise ValueError(f"nights must be 1 to 90; got {nights}")
        start, end = window(nights + 1)
        sleep = await whoop.collect(SLEEP, start, end, nights * 3 + 10)
        return SleepStagesOutput.model_validate(build_sleep_stages(nights, sleep=sleep))

    @mcp.tool(annotations=READ_ONLY)
    async def get_recovery_for_cycle(cycle_id: int) -> dict[str, Any]:
        """Get the recovery record tied to a specific cycle id.

        Args:
            cycle_id: A cycle id, from get_recent_cycles or get_today.
        """
        return await whoop.request(f"{CYCLE}/{cycle_id}/recovery")

    @mcp.tool(annotations=READ_ONLY)
    async def get_workout(workout_id: str) -> dict[str, Any]:
        """Get full detail for a single workout by id (UUID).

        Args:
            workout_id: A workout id, from get_recent_workouts.
        """
        return await whoop.request(f"{WORKOUT}/{workout_id}")

    @mcp.tool(annotations=READ_ONLY)
    async def get_sleep(sleep_id: str) -> dict[str, Any]:
        """Get full detail for a single sleep activity by id (UUID).

        Args:
            sleep_id: A sleep id, from get_recent_sleep or get_today.
        """
        return await whoop.request(f"{SLEEP}/{sleep_id}")

    @mcp.tool(annotations=READ_ONLY)
    async def get_cycle(cycle_id: int) -> dict[str, Any]:
        """Get full detail for a single cycle by id.

        Args:
            cycle_id: A cycle id, from get_recent_cycles or get_today.
        """
        return await whoop.request(f"{CYCLE}/{cycle_id}")

    @mcp.tool(annotations=READ_ONLY)
    async def get_today() -> TodayOutput:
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
        return TodayOutput.model_validate(out)
