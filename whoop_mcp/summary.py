"""Turn raw WHOOP records into a compact trend summary.

Standard library only. Every function tolerates missing fields and unscored
records, because WHOOP returns PENDING_SCORE / UNSCORABLE records with no score.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from math import ceil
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
        # A 0% recovery is a red day; only a missing score is left out.
        "red_days": sum(
            1
            for s in scores
            if s.get("recovery_score") is not None and 0 <= s["recovery_score"] < 34
        ),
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


# ---------------------------------------------------------------------------
# Strain versus the next night and next morning
# ---------------------------------------------------------------------------

# The next night's main sleep must start at least this long after the cycle starts
# (so the sleep that opened the cycle is never counted) and no later than the maximum.
NEXT_NIGHT_MIN_GAP = timedelta(hours=3)
NEXT_NIGHT_MAX_GAP = timedelta(hours=36)
# With fewer paired days than this, "high strain" falls back to a fixed cutoff.
MIN_DAYS_FOR_THIRDS = 6
FIXED_HIGH_STRAIN = 14.0
# Each group needs at least this many paired days before averages are shown.
MIN_DAYS_PER_GROUP = 4


def _parse_time(value: Any) -> datetime | None:
    """Parse a WHOOP ISO 8601 timestamp ("2026-01-05T03:00:00.000Z") as UTC."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _avg(values: Iterable[Any]) -> float | None:
    kept = [v for v in (_number(x) for x in values) if v is not None]
    return mean(kept) if kept else None


def pair_strain_with_next_night(
    cycles: Iterable[dict[str, Any]],
    sleep: Iterable[dict[str, Any]],
    recovery: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Pair each scored cycle's day strain with the following night and morning.

    The next night is the main (non-nap) scored sleep that starts between 3 and 36 hours
    after the cycle starts. When sleeps carry a cycle_id, the one that belongs to the next
    cycle wins; otherwise the earliest one in that range is used. The next morning's
    recovery is the scored recovery whose sleep_id is that sleep, or else the one whose
    cycle_id is the next cycle. A day with neither is left out. Oldest first.
    """
    timed: list[tuple[datetime, dict[str, Any]]] = []
    for cycle in cycles:
        start = _parse_time(cycle.get("start"))
        if start is not None:
            timed.append((start, cycle))
    timed.sort(key=lambda item: item[0])

    nights: list[tuple[datetime, dict[str, Any]]] = []
    for record in _scored(sleep):
        start = _parse_time(record.get("start"))
        if start is not None and not record.get("nap"):
            nights.append((start, record))

    by_sleep: dict[Any, dict[str, Any]] = {}
    by_cycle: dict[Any, dict[str, Any]] = {}
    for record in _scored(recovery):
        if record.get("sleep_id") is not None:
            by_sleep[record["sleep_id"]] = record
        if record.get("cycle_id") is not None:
            by_cycle[record["cycle_id"]] = record

    pairs: list[dict[str, Any]] = []
    for index, (start, cycle) in enumerate(timed):
        score = cycle.get("score")
        if cycle.get("score_state", "SCORED") != "SCORED" or not isinstance(score, dict):
            continue
        strain = _number(score.get("strain"))
        if strain is None:
            continue

        next_id = None
        if index + 1 < len(timed):
            next_start, next_cycle = timed[index + 1]
            if next_start - start <= NEXT_NIGHT_MAX_GAP:
                next_id = next_cycle.get("id")

        candidates = [
            record
            for night_start, record in nights
            if start + NEXT_NIGHT_MIN_GAP <= night_start <= start + NEXT_NIGHT_MAX_GAP
        ]
        night = None
        if next_id is not None:
            night = next((r for r in candidates if r.get("cycle_id") == next_id), None)
        if night is None and candidates:
            night = candidates[0]

        morning = None
        if night is not None and night.get("id") is not None:
            morning = by_sleep.get(night["id"])
        if morning is None and next_id is not None:
            morning = by_cycle.get(next_id)

        if night is None and morning is None:
            continue
        sleep_score = night["score"] if night is not None else {}
        recovery_score = morning["score"] if morning is not None else {}
        pairs.append(
            {
                "cycle_id": cycle.get("id"),
                "cycle_start": cycle.get("start"),
                "strain": strain,
                "hours_asleep": _hours_asleep(sleep_score) if night is not None else None,
                "sleep_performance_percentage": sleep_score.get("sleep_performance_percentage"),
                "recovery_score": recovery_score.get("recovery_score"),
                "hrv_rmssd_milli": recovery_score.get("hrv_rmssd_milli"),
            }
        )
    return pairs


def high_strain_cutoff(strains: list[float]) -> tuple[float, str]:
    """The day strain at or above which a day counts as high strain, and the rule used.

    With 6 or more days: the strain of the day ranked at the top third (so the top third
    of days, plus any ties at the cutoff). With fewer days: a fixed cutoff of 14.
    """
    if len(strains) < MIN_DAYS_FOR_THIRDS:
        return FIXED_HIGH_STRAIN, "fixed"
    ranked = sorted(strains, reverse=True)
    return ranked[ceil(len(ranked) / 3) - 1], "top_third"


_GROUP_METRICS = (
    ("avg_strain", "strain"),
    ("next_night_hours_asleep", "hours_asleep"),
    ("next_night_sleep_performance_percentage", "sleep_performance_percentage"),
    ("next_morning_recovery_score", "recovery_score"),
    ("next_morning_hrv_rmssd_milli", "hrv_rmssd_milli"),
)


def _group_means(pairs: list[dict[str, Any]]) -> dict[str, float | None]:
    return {name: _avg(p.get(field) for p in pairs) for name, field in _GROUP_METRICS}


def build_strain_vs_next_night(
    days: int,
    cycles: list[dict[str, Any]],
    sleep: list[dict[str, Any]],
    recovery: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compare the night and morning after high-strain days with those after other days."""
    pairs = pair_strain_with_next_night(cycles, sleep, recovery)
    cutoff, rule = high_strain_cutoff([p["strain"] for p in pairs])
    high = [p for p in pairs if p["strain"] >= cutoff]
    lower = [p for p in pairs if p["strain"] < cutoff]

    if rule == "top_third":
        split_rule = (
            f"High strain means the top third of your paired days by day strain: "
            f"{_round(cutoff)} or more in this window. Lower strain is every other paired day."
        )
    else:
        split_rule = (
            f"Fewer than {MIN_DAYS_FOR_THIRDS} paired days, so high strain means a day strain "
            f"of {_round(cutoff)} or more. Lower strain is every other paired day."
        )

    out: dict[str, Any] = {
        "window_days": days,
        "paired_days": len(pairs),
        "split_rule": split_rule,
        "high_strain_cutoff": _round(cutoff),
        "high_strain": {"days": len(high)},
        "lower_strain": {"days": len(lower)},
        "difference_high_minus_lower": None,
        "message": None,
        "how_to_read": (
            "Each day's strain is paired with the main sleep that followed it and the next "
            "morning's recovery and HRV. 'difference_high_minus_lower' is the high-strain "
            "average minus the lower-strain average, so a negative number means it was lower "
            "after hard days. This is a correlation over your own data, not proof that strain "
            "caused the difference, and it is not medical advice. Unscored records and naps "
            "are left out."
        ),
    }
    if len(high) < MIN_DAYS_PER_GROUP or len(lower) < MIN_DAYS_PER_GROUP:
        out["message"] = (
            f"Not enough data to compare: each group needs at least {MIN_DAYS_PER_GROUP} "
            f"paired days, and this window has {len(high)} high-strain and {len(lower)} "
            "lower-strain days. Try a longer window."
        )
        return out

    high_means = _group_means(high)
    lower_means = _group_means(lower)
    out["high_strain"].update({k: _round(v) for k, v in high_means.items()})
    out["lower_strain"].update({k: _round(v) for k, v in lower_means.items()})
    out["difference_high_minus_lower"] = {
        k: None if high_means[k] is None or lower_means[k] is None
        else _round(high_means[k] - lower_means[k])
        for k in high_means
    }
    return out


# ---------------------------------------------------------------------------
# Week-by-week summary
# ---------------------------------------------------------------------------


def iso_week_start(day: date) -> date:
    """The Monday that starts the ISO week containing this date."""
    return day - timedelta(days=day.weekday())


def week_starts(weeks: int, today: date) -> list[date]:
    """Mondays of the last N ISO weeks, oldest first, ending with the current week."""
    current = iso_week_start(today)
    return [current - timedelta(weeks=n) for n in range(weeks - 1, -1, -1)]


def _by_day(records: Iterable[dict[str, Any]]) -> list[tuple[date, dict[str, Any]]]:
    out = []
    for record in records:
        moment = _parse_time(_timestamp(record))
        if moment is not None:
            out.append((moment.date(), record))
    return out


def build_weekly_summary(
    recovery: list[dict[str, Any]],
    sleep: list[dict[str, Any]],
    cycles: list[dict[str, Any]],
    workouts: list[dict[str, Any]],
    starts: list[date] | None = None,
) -> dict[str, Any]:
    """One row per ISO week (Monday start, UTC), oldest first.

    Each record counts in the week of its own UTC timestamp: "start" for sleep, cycles and
    workouts, "created_at" for recovery. Unscored records and naps are left out. With
    `starts`, exactly those weeks are returned (empty weeks included) and records outside
    them are ignored; without it, every week that has data is returned.
    """
    rec = _by_day(_scored(recovery))
    nights = _by_day(r for r in _scored(sleep) if not r.get("nap"))
    days_of_cycles = _by_day(_scored(cycles))
    sessions = _by_day(_scored(workouts))

    if starts is None:
        seen = {iso_week_start(d) for d, _ in rec + nights + days_of_cycles + sessions}
        starts = sorted(seen)

    def in_week(items: list[tuple[date, dict[str, Any]]], monday: date):
        end = monday + timedelta(days=7)
        return [(d, r) for d, r in items if monday <= d < end]

    rows = []
    for monday in starts:
        week_rec = in_week(rec, monday)
        week_nights = in_week(nights, monday)
        week_cycles = in_week(days_of_cycles, monday)
        rec_scores = [r["score"] for _, r in week_rec]
        night_scores = [r["score"] for _, r in week_nights]
        strains = [
            v for v in (_number(r["score"].get("strain")) for _, r in week_cycles) if v is not None
        ]
        iso = monday.isocalendar()
        rows.append(
            {
                "week_start": monday.isoformat(),
                "iso_week": f"{iso[0]}-W{iso[1]:02d}",
                "days_with_data": len({d for d, _ in week_rec + week_nights + week_cycles}),
                "avg_recovery_score": _round(_avg(s.get("recovery_score") for s in rec_scores)),
                "avg_hrv_rmssd_milli": _round(_avg(s.get("hrv_rmssd_milli") for s in rec_scores)),
                "avg_resting_heart_rate": _round(
                    _avg(s.get("resting_heart_rate") for s in rec_scores)
                ),
                "avg_hours_asleep": _round(_avg(_hours_asleep(s) for s in night_scores)),
                "avg_sleep_performance_percentage": _round(
                    _avg(s.get("sleep_performance_percentage") for s in night_scores)
                ),
                "avg_day_strain": _round(mean(strains)) if strains else None,
                "total_day_strain": _round(sum(strains)) if strains else None,
                "workout_count": len(in_week(sessions, monday)),
            }
        )

    return {
        "weeks": len(rows),
        "how_to_read": (
            "One row per ISO week (Monday to Sunday, UTC), oldest first. The newest row can "
            "be a week in progress. Each record counts in the week of its own UTC start time "
            "(created_at for recovery). 'days_with_data' counts days with any scored recovery, "
            "sleep or cycle. Unscored records and naps are left out; empty weeks show nulls."
        ),
        "rows": rows,
    }
