"""Turn raw WHOOP records into a compact trend summary.

Standard library only. Every function tolerates missing fields and unscored
records, because WHOOP returns PENDING_SCORE / UNSCORABLE records with no score.
"""
from __future__ import annotations

from collections import Counter
from statistics import mean
from typing import Any, Iterable

MS_PER_HOUR = 3_600_000


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


def _timestamp(record: dict[str, Any]) -> str:
    # Sleep, workouts and cycles carry "start"; recovery carries "created_at".
    return record.get("start") or record.get("created_at") or ""


def _scored(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    kept = [
        r
        for r in records
        if isinstance(r.get("score"), dict) and r.get("score_state", "SCORED") == "SCORED"
    ]
    return sorted(kept, key=_timestamp)


def stats(values: list[float]) -> dict[str, Any] | None:
    """Average, range and direction for a series that is ordered oldest to newest.

    "change" is the average of the newer half minus the average of the older half,
    so a positive number means the metric went up over the window.
    """
    values = [v for v in values if isinstance(v, (int, float))]
    if not values:
        return None
    out: dict[str, Any] = {
        "avg": _round(mean(values)),
        "min": _round(min(values)),
        "max": _round(max(values)),
        "days_with_data": len(values),
        "change": None,
    }
    if len(values) >= 4:
        half = len(values) // 2
        out["change"] = _round(mean(values[-half:]) - mean(values[:half]))
    return out


def summarize_recovery(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    scored = _scored(records)
    scores = [r["score"] for r in scored]
    return {
        "recovery_score": stats([s.get("recovery_score") for s in scores]),
        "hrv_rmssd_milli": stats([s.get("hrv_rmssd_milli") for s in scores]),
        "resting_heart_rate": stats([s.get("resting_heart_rate") for s in scores]),
        "green_days": sum(1 for s in scores if (s.get("recovery_score") or 0) >= 67),
        "yellow_days": sum(1 for s in scores if 34 <= (s.get("recovery_score") or -1) < 67),
        "red_days": sum(1 for s in scores if 0 <= (s.get("recovery_score") or -1) < 34),
    }


def _hours_asleep(score: dict[str, Any]) -> float | None:
    stages = score.get("stage_summary") or {}
    parts = [
        stages.get("total_light_sleep_time_milli"),
        stages.get("total_slow_wave_sleep_time_milli"),
        stages.get("total_rem_sleep_time_milli"),
    ]
    if any(p is None for p in parts):
        return None
    return sum(parts) / MS_PER_HOUR


def summarize_sleep(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    nights = [r for r in _scored(records) if not r.get("nap")]
    scores = [r["score"] for r in nights]
    return {
        "hours_asleep": stats([_hours_asleep(s) for s in scores]),
        "sleep_performance_percentage": stats(
            [s.get("sleep_performance_percentage") for s in scores]
        ),
        "sleep_efficiency_percentage": stats(
            [s.get("sleep_efficiency_percentage") for s in scores]
        ),
        "sleep_consistency_percentage": stats(
            [s.get("sleep_consistency_percentage") for s in scores]
        ),
        "respiratory_rate": stats([s.get("respiratory_rate") for s in scores]),
    }


def summarize_cycles(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    scores = [r["score"] for r in _scored(records)]
    return {
        "day_strain": stats([s.get("strain") for s in scores]),
        "kilojoule": stats([s.get("kilojoule") for s in scores]),
    }


def summarize_workouts(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    scored = _scored(records)
    strains = [r["score"].get("strain") for r in scored]
    sports = Counter(r.get("sport_name") or "unknown" for r in scored)
    return {
        "count": len(scored),
        "strain": stats(strains),
        "by_sport": dict(sports.most_common()),
    }


def build_trends(
    days: int,
    recovery: list[dict[str, Any]],
    sleep: list[dict[str, Any]],
    cycles: list[dict[str, Any]],
    workouts: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "window_days": days,
        "how_to_read": (
            "avg/min/max cover the window. 'change' is the newer half's average minus the "
            "older half's average (positive means it went up). Unscored records and naps "
            "are left out."
        ),
        "recovery": summarize_recovery(recovery),
        "sleep": summarize_sleep(sleep),
        "cycles": summarize_cycles(cycles),
        "workouts": summarize_workouts(workouts),
    }
