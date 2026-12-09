"""Synthetic WHOOP records and the summary-tool calls whose text output is pinned in golden files.

Standard library only. Records follow the v2 API shapes on developer.whoop.com (cycle, sleep,
recovery, workout); every value is made up. serve() answers the list paths the way the WHOOP
API does: newest first, start inclusive and end exclusive, pages of up to 25 with a
next_token. test_structured_output.py serves these through httpx.MockTransport to a real
WhoopClient and calls the tools through FastMCP.

The golden files in tests/golden/ hold each case's text content as the server returned it
before the summary tools had output types (main at 6512629), so the tests can show that adding
the types left the text unchanged. The get_workout_breakdown and get_sleep_stages files hold
each tool's text as it was when the tool was added.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

GOLDEN_DIR = Path(__file__).resolve().parent / "golden"

# A fixed clock for the tools (a Wednesday afternoon, UTC).
NOW = datetime(2026, 3, 18, 15, 30, tzinfo=timezone.utc)

CYCLE_PATH = "/developer/v2/cycle"
SLEEP_PATH = "/developer/v2/activity/sleep"
RECOVERY_PATH = "/developer/v2/recovery"
WORKOUT_PATH = "/developer/v2/activity/workout"
LIST_PATHS = (CYCLE_PATH, SLEEP_PATH, RECOVERY_PATH, WORKOUT_PATH)

MS_PER_MINUTE = 60_000
MS_PER_HOUR = 3_600_000
PAGE_MAX = 25
SPORTS = ("running", "cycling", "weightlifting", "yoga")


def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _uuid(kind: int, index: int) -> str:
    return f"{kind:08x}-0000-4000-8000-{index:012d}"


def history(days: int) -> dict[str, list[dict[str, Any]]]:
    """Cycles, sleeps (with naps), recoveries and workouts for the `days` days up to NOW.

    Values follow simple patterns so every summary has something to say: integers and
    fractions both appear, a few records are unscored (a walk every twelfth day among them),
    one night has no timezone_offset and one is in another zone, one workout has no sport_name,
    the oldest recovery has no SpO2 or skin temperature, and the newest recovery is calibrating,
    with a low HRV and a high resting heart rate.
    """
    cycles: list[dict[str, Any]] = []
    sleeps: list[dict[str, Any]] = []
    recoveries: list[dict[str, Any]] = []
    workouts: list[dict[str, Any]] = []
    # The newest cycle starts early on NOW's own day and is still in progress.
    first_day = (NOW - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    for i in range(days):
        start = first_day + timedelta(days=i, hours=3, minutes=(i % 4) * 10)
        cycle_id = 900_000 + i
        cycle: dict[str, Any] = {
            "id": cycle_id,
            "user_id": 10129,
            "created_at": stamp(start + timedelta(minutes=2)),
            "updated_at": stamp(start + timedelta(minutes=3)),
            "start": stamp(start),
            "timezone_offset": "-05:00",
            "score_state": "SCORED",
            "score": {
                "strain": round(5.2 + ((i * 7) % 13) * 1.137, 4),
                "kilojoule": 7_000 + (i * 413) % 5_000 if i % 3 else 8_123.25,
                "average_heart_rate": 58 + i % 9,
                "max_heart_rate": 150 + (i * 5) % 35,
            },
        }
        if i < days - 1:
            cycle["end"] = stamp(start + timedelta(days=1, minutes=((i + 1) % 4 - i % 4) * 10))
        if i % 11 == 5:
            cycle["score_state"] = "PENDING_SCORE"
            del cycle["score"]
        cycles.append(cycle)

        asleep = 6 * MS_PER_HOUR + ((i * 37) % 150) * MS_PER_MINUTE
        end = start + timedelta(milliseconds=asleep + (20 + i % 30) * MS_PER_MINUTE)
        sleep_id = _uuid(0x5E1D, i)
        sleep: dict[str, Any] = {
            "id": sleep_id,
            "cycle_id": cycle_id,
            "user_id": 10129,
            "created_at": stamp(end + timedelta(minutes=4)),
            "updated_at": stamp(end + timedelta(minutes=5)),
            "start": stamp(start),
            "end": stamp(end),
            "timezone_offset": "+01:00" if i == days - 4 else "-05:00",
            "nap": False,
            "score_state": "SCORED",
            "score": {
                "stage_summary": {
                    "total_in_bed_time_milli": asleep + (20 + i % 30) * MS_PER_MINUTE,
                    "total_awake_time_milli": (20 + i % 30) * MS_PER_MINUTE,
                    "total_no_data_time_milli": 0,
                    "total_light_sleep_time_milli": asleep // 2,
                    "total_slow_wave_sleep_time_milli": asleep // 4,
                    "total_rem_sleep_time_milli": asleep - asleep // 2 - asleep // 4,
                    "sleep_cycle_count": 3 + i % 3,
                    "disturbance_count": 5 + i % 7,
                },
                "sleep_needed": {
                    "baseline_milli": 8 * MS_PER_HOUR - (i % 5) * 7 * MS_PER_MINUTE,
                    "need_from_sleep_debt_milli": (i % 3) * 25 * MS_PER_MINUTE,
                    "need_from_recent_strain_milli": (i % 2) * 11 * MS_PER_MINUTE,
                    "need_from_recent_nap_milli": -15 * MS_PER_MINUTE if i % 5 == 1 else 0,
                },
                "respiratory_rate": round(14.2 + (i % 7) * 0.31, 3),
                "sleep_performance_percentage": 70 + (i * 3) % 29,
                "sleep_consistency_percentage": 60 + (i * 5) % 35,
                "sleep_efficiency_percentage": round(88.5 + (i % 6) * 1.25, 2),
            },
        }
        if i == days - 3:
            del sleep["timezone_offset"]
        if i % 13 == 6:
            sleep["score_state"] = "UNSCORABLE"
            del sleep["score"]
        sleeps.append(sleep)

        if i % 5 == 0:
            nap_start = start + timedelta(hours=11)
            sleeps.append(
                {
                    "id": _uuid(0xA9, i),
                    "cycle_id": cycle_id,
                    "user_id": 10129,
                    "created_at": stamp(nap_start + timedelta(minutes=40)),
                    "updated_at": stamp(nap_start + timedelta(minutes=41)),
                    "start": stamp(nap_start),
                    "end": stamp(nap_start + timedelta(minutes=35)),
                    "timezone_offset": "-05:00",
                    "nap": True,
                    "score_state": "SCORED",
                    "score": {
                        "stage_summary": {
                            "total_in_bed_time_milli": 35 * MS_PER_MINUTE,
                            "total_awake_time_milli": 5 * MS_PER_MINUTE,
                            "total_no_data_time_milli": 0,
                            "total_light_sleep_time_milli": 20 * MS_PER_MINUTE,
                            "total_slow_wave_sleep_time_milli": 5 * MS_PER_MINUTE,
                            "total_rem_sleep_time_milli": 5 * MS_PER_MINUTE,
                            "sleep_cycle_count": 1,
                            "disturbance_count": 1,
                        },
                        "sleep_needed": {"baseline_milli": 0},
                        "respiratory_rate": 14.0,
                        "sleep_performance_percentage": 100,
                        "sleep_consistency_percentage": 0,
                        "sleep_efficiency_percentage": 85.7,
                    },
                }
            )

        recovery: dict[str, Any] = {
            "cycle_id": cycle_id,
            "sleep_id": sleep_id,
            "user_id": 10129,
            "created_at": stamp(end + timedelta(minutes=6)),
            "updated_at": stamp(end + timedelta(minutes=7)),
            "score_state": "SCORED",
            "score": {
                "user_calibrating": i == days - 1,
                "recovery_score": 20 + (i * 17) % 76,
                "resting_heart_rate": 50 + (i * 3) % 9,
                "hrv_rmssd_milli": round(38.5 + (i * 11) % 30 + (i % 4) * 0.125, 3),
                "spo2_percentage": round(95.0 + (i % 5) * 0.4, 1),
                "skin_temp_celsius": round(33.1 + (i % 6) * 0.07, 2),
            },
        }
        if i == days - 1:  # a low HRV and a high resting heart rate this morning
            recovery["score"].update(hrv_rmssd_milli=21.75, resting_heart_rate=66)
        if i == 0:
            del recovery["score"]["spo2_percentage"]
            del recovery["score"]["skin_temp_celsius"]
        if i % 13 == 6:
            recovery["score_state"] = "UNSCORABLE"
            del recovery["score"]
        recoveries.append(recovery)

        if i % 2 == 0:
            w_start = start + timedelta(hours=8, minutes=i % 50)
            w_end = w_start + timedelta(minutes=30 + i % 45)
            workout: dict[str, Any] = {
                "id": _uuid(0x3017, i),
                "user_id": 10129,
                "created_at": stamp(w_end + timedelta(minutes=1)),
                "updated_at": stamp(w_end + timedelta(minutes=2)),
                "start": stamp(w_start),
                "end": stamp(w_end),
                "timezone_offset": "-05:00",
                "sport_name": SPORTS[(i // 2) % len(SPORTS)],
                "score_state": "SCORED",
                "score": {
                    "strain": round(6.0 + (i % 9) * 0.93, 4),
                    "average_heart_rate": 120 + i % 30,
                    "max_heart_rate": 160 + i % 25,
                    "kilojoule": round(900.0 + i * 12.5, 1),
                    "percent_recorded": 100,
                    "distance_meter": 5_000 + i * 10,
                    "zone_durations": {
                        f"zone_{name}_milli": n * 4 * MS_PER_MINUTE
                        for n, name in enumerate(("zero", "one", "two", "three", "four", "five"))
                    },
                },
            }
            if i % 10 == 4:
                del workout["sport_name"]
            workouts.append(workout)
        if i % 12 == 7:  # a short walk WHOOP could not score
            w_start = start + timedelta(hours=12, minutes=15)
            workouts.append(
                {
                    "id": _uuid(0x3018, i),
                    "user_id": 10129,
                    "created_at": stamp(w_start + timedelta(minutes=19)),
                    "updated_at": stamp(w_start + timedelta(minutes=20)),
                    "start": stamp(w_start),
                    "end": stamp(w_start + timedelta(minutes=18)),
                    "timezone_offset": "-05:00",
                    "sport_name": "walking",
                    "score_state": "UNSCORABLE",
                }
            )

    def newest_first(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(records, key=_when, reverse=True)

    return {
        CYCLE_PATH: newest_first(cycles),
        SLEEP_PATH: newest_first(sleeps),
        RECOVERY_PATH: newest_first(recoveries),
        WORKOUT_PATH: newest_first(workouts),
    }


def _when(record: dict[str, Any]) -> str:
    return str(record.get("start") or record.get("created_at"))


# Data sets: records by path. A path missing from a data set answers with an error.
DATA: dict[str, dict[str, list[dict[str, Any]]]] = {
    "full": history(75),
    "short": history(3),
    "empty": {path: [] for path in LIST_PATHS},
    "errors": {CYCLE_PATH: history(3)[CYCLE_PATH]},
}

# (case name, data set, tool, arguments). Each case's text is in tests/golden/<case>.json.
CASES: tuple[tuple[str, str, str, dict[str, Any]], ...] = (
    ("full_trends_30", "full", "get_trends", {"days": 30}),
    ("full_trends_7", "full", "get_trends", {"days": 7}),
    ("full_strain_60", "full", "get_strain_vs_next_night", {"days": 60}),
    ("full_weekly_8", "full", "get_weekly_summary", {"weeks": 8}),
    ("full_weekly_2", "full", "get_weekly_summary", {"weeks": 2}),
    ("full_sleep_debt_14", "full", "get_sleep_debt", {"nights": 14}),
    ("full_sleep_debt_3", "full", "get_sleep_debt", {"nights": 3}),
    ("full_baseline_30", "full", "get_baseline_check", {"baseline_days": 30}),
    ("full_sleep_timing_14", "full", "get_sleep_timing", {"nights": 14}),
    ("full_workout_breakdown_30", "full", "get_workout_breakdown", {"days": 30}),
    ("full_workout_breakdown_7", "full", "get_workout_breakdown", {"days": 7}),
    ("full_sleep_stages_14", "full", "get_sleep_stages", {"nights": 14}),
    ("full_sleep_stages_3", "full", "get_sleep_stages", {"nights": 3}),
    ("full_today", "full", "get_today", {}),
    ("short_trends", "short", "get_trends", {}),
    ("short_strain", "short", "get_strain_vs_next_night", {}),
    ("short_weekly", "short", "get_weekly_summary", {}),
    ("short_sleep_debt", "short", "get_sleep_debt", {}),
    ("short_baseline", "short", "get_baseline_check", {}),
    ("short_sleep_timing", "short", "get_sleep_timing", {}),
    ("short_workout_breakdown", "short", "get_workout_breakdown", {}),
    ("short_sleep_stages", "short", "get_sleep_stages", {}),
    ("short_today", "short", "get_today", {}),
    ("empty_trends", "empty", "get_trends", {}),
    ("empty_strain", "empty", "get_strain_vs_next_night", {}),
    ("empty_weekly", "empty", "get_weekly_summary", {}),
    ("empty_sleep_debt", "empty", "get_sleep_debt", {}),
    ("empty_baseline", "empty", "get_baseline_check", {}),
    ("empty_sleep_timing", "empty", "get_sleep_timing", {}),
    ("empty_workout_breakdown", "empty", "get_workout_breakdown", {}),
    ("empty_sleep_stages", "empty", "get_sleep_stages", {}),
    ("empty_today", "empty", "get_today", {}),
    ("errors_today", "errors", "get_today", {}),
)

SUMMARY_TOOLS = (
    "get_trends",
    "get_strain_vs_next_night",
    "get_weekly_summary",
    "get_sleep_debt",
    "get_baseline_check",
    "get_sleep_timing",
    "get_workout_breakdown",
    "get_sleep_stages",
    "get_today",
)


def serve(
    data: dict[str, list[dict[str, Any]]], path: str, params: dict[str, Any]
) -> tuple[int, Any]:
    """The WHOOP API's answer to a list request: (HTTP status, JSON body)."""
    if path not in data:
        return 503, {"error": "unavailable"}
    start = parse(str(params["start"])) if params.get("start") else None
    end = parse(str(params["end"])) if params.get("end") else None
    matching = [
        record
        for record in data[path]
        if (start is None or parse(_when(record)) >= start)
        and (end is None or parse(_when(record)) < end)
    ]
    limit = max(1, min(int(params.get("limit") or PAGE_MAX), PAGE_MAX))
    offset = int(params.get("nextToken") or 0)
    page = matching[offset : offset + limit]
    more = offset + limit < len(matching)
    return 200, {"records": page, "next_token": str(offset + limit) if more else None}


def golden_path(case: str) -> Path:
    return GOLDEN_DIR / f"{case}.json"
