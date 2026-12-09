"""Turn raw WHOOP records into a compact trend summary.

Standard library only. Every function tolerates missing fields and unscored
records, because WHOOP returns PENDING_SCORE / UNSCORABLE records with no score.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from math import atan2, ceil, cos, hypot, pi, sin, sqrt
from statistics import mean, stdev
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


def stats(values: list[Any]) -> dict[str, Any] | None:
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
    parts: list[Any] = [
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

    high_means: dict[str, Any] = _group_means(high)
    lower_means: dict[str, Any] = _group_means(lower)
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

    def in_week(
        items: list[tuple[date, dict[str, Any]]], monday: date
    ) -> list[tuple[date, dict[str, Any]]]:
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


# ---------------------------------------------------------------------------
# Local time from a record's timezone_offset
# ---------------------------------------------------------------------------

_OFFSET = re.compile(r"([+-])(\d{2}):?(\d{2})")


def parse_offset(value: Any) -> timedelta | None:
    """Parse a WHOOP timezone_offset ("+hh:mm", "-hh:mm" or "Z"). None if it is unusable."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text in ("Z", "z"):
        return timedelta(0)
    match = _OFFSET.fullmatch(text)
    if match is None:
        return None
    hours, minutes = int(match.group(2)), int(match.group(3))
    if hours > 14 or minutes >= 60:
        return None
    offset = timedelta(hours=hours, minutes=minutes)
    return -offset if match.group(1) == "-" else offset


def local_time(value: Any, offset_text: Any) -> tuple[datetime | None, bool]:
    """A UTC timestamp moved to the record's own offset, and whether that offset was usable.

    Without a usable timezone_offset the time stays in UTC and the flag is False.
    """
    moment = _parse_time(value)
    if moment is None:
        return None, False
    offset = parse_offset(offset_text)
    if offset is None:
        return moment, False
    return moment.astimezone(timezone(offset)), True


def _main_sleeps(sleep: Iterable[dict[str, Any]], nights: int) -> list[dict[str, Any]]:
    """The newest `nights` scored main (non-nap) sleeps, oldest first."""
    main = [r for r in _scored(sleep) if not r.get("nap")]
    return main[-nights:] if nights > 0 else []


# ---------------------------------------------------------------------------
# Sleep need versus sleep actually got
# ---------------------------------------------------------------------------

# The parts of WHOOP's sleep need (score.sleep_needed), in milliseconds. WHOOP's API docs:
# baseline_milli is "the amount of sleep a user needed based on historical trends";
# need_from_sleep_debt_milli is "the difference between the amount of sleep the user's body
# required and the amount the user actually got" (sleep missed before this sleep);
# need_from_recent_strain_milli is "additional sleep need accrued based on the user's strain";
# need_from_recent_nap_milli is a "reduction in sleep need ... based on the user's recent nap
# activity (negative value or zero)". The total need is their sum. baseline_milli is required.
# A missing adjustment counts as zero.
SLEEP_NEED_PARTS = (
    ("baseline", "baseline_milli"),
    ("from_sleep_debt", "need_from_sleep_debt_milli"),
    ("from_recent_strain", "need_from_recent_strain_milli"),
    ("from_recent_nap", "need_from_recent_nap_milli"),
)


def sleep_need_parts(score: dict[str, Any]) -> dict[str, float] | None:
    """WHOOP's sleep need for one sleep, in hours, by part and in total. None if unknown.

    total is WHOOP's full need, debt included. without_debt is the same need without the
    sleep-debt part: the baseline plus the strain and nap adjustments.
    """
    needed = score.get("sleep_needed")
    if not isinstance(needed, dict) or _number(needed.get("baseline_milli")) is None:
        return None
    parts = {
        name: (_number(needed.get(field)) or 0.0) / MS_PER_HOUR
        for name, field in SLEEP_NEED_PARTS
    }
    parts["total"] = sum(parts.values())
    parts["without_debt"] = parts["total"] - parts["from_sleep_debt"]
    return parts


def _round2(value: float | None) -> float | None:
    return _round(value, 2)


def _minus(a: float | None, b: float | None) -> float | None:
    return a - b if a is not None and b is not None else None


def sleep_need_rows(sleep: Iterable[dict[str, Any]], nights: int) -> list[dict[str, Any]]:
    """One row per scored main sleep (the newest `nights`), oldest first, unrounded.

    hours_needed_whoop is WHOOP's full sleep need for that night, which includes sleep debt
    carried over from earlier nights. hours_needed_without_debt leaves that part out: the
    baseline plus the strain and nap adjustments. hours_asleep is light + deep (SWS) + REM.
    hours_short_of_whoop_need and hours_short_without_debt are each need minus hours asleep
    (positive means less sleep than that need). Each is None when the record lacks the
    fields. woke_on is the local date the sleep ended, from the record's timezone_offset (UTC
    without one). need_parts splits WHOOP's need by part.
    """
    rows: list[dict[str, Any]] = []
    for record in _main_sleeps(sleep, nights):
        score = record["score"]
        need = sleep_need_parts(score)
        whoop_need = need["total"] if need is not None else None
        own_need = need["without_debt"] if need is not None else None
        asleep = _hours_asleep(score)
        woke, _ = local_time(record.get("end"), record.get("timezone_offset"))
        rows.append(
            {
                "sleep_id": record.get("id"),
                "woke_on": woke.date().isoformat() if woke is not None else None,
                "hours_needed_whoop": whoop_need,
                "hours_asleep": asleep,
                "hours_short_of_whoop_need": _minus(whoop_need, asleep),
                "hours_needed_without_debt": own_need,
                "hours_short_without_debt": _minus(own_need, asleep),
                "sleep_performance_percentage": score.get("sleep_performance_percentage"),
                "need_parts": need,
            }
        )
    return rows


_HOURS_FIELDS = (
    "hours_needed_whoop",
    "hours_asleep",
    "hours_short_of_whoop_need",
    "hours_needed_without_debt",
    "hours_short_without_debt",
)


def build_sleep_debt(nights: int, sleep: list[dict[str, Any]]) -> dict[str, Any]:
    """Sleep need versus hours asleep over the newest N main sleeps.

    WHOOP's need for each night already includes sleep debt carried over from earlier nights,
    so adding up "WHOOP's need minus hours asleep" over several nights would count the same
    missed sleep again on each later night. The period total therefore uses each night's need
    without the sleep-debt part (baseline plus strain and nap adjustments), so every missed
    hour counts once. The per-night shortfall against WHOOP's full need is kept, labeled as
    such, and is not added up.
    """
    rows = sleep_need_rows(sleep, nights)
    complete = [r for r in rows if r["hours_short_without_debt"] is not None]
    out: dict[str, Any] = {
        "nights_requested": nights,
        "nights_with_data": len(complete),
        "summary": None,
        "latest_need_breakdown_hours": None,
        "nights": [],
        "message": None,
        "how_to_read": (
            "Each night shows two needs. hours_needed_whoop is WHOOP's full sleep need for "
            "that night: your baseline, plus extra for recent strain, minus credit for recent "
            "naps, plus sleep debt, which is WHOOP's carry-over of sleep missed on earlier "
            "nights. hours_short_of_whoop_need is that need minus hours asleep, for that night "
            "only; do not add it up across nights, because each night's debt part repeats "
            "shortfalls already counted on earlier nights. hours_needed_without_debt is the "
            "same need without the sleep-debt part, and hours_short_without_debt is that need "
            "minus hours asleep: the night's own shortfall. In summary, total_hours_short adds "
            "up hours_short_without_debt over the nights, so each missed hour counts once and "
            "nights with extra sleep offset short ones; avg_hours_short is its average per "
            "night, and avg_hours_needed_without_debt is the average of that need. "
            "nights_meeting_whoop_need counts nights with hours asleep at or above WHOOP's full "
            "need. sleep_debt_before_window_hours is the sleep debt WHOOP carried into the "
            "first night from before these nights, which total_hours_short leaves out. "
            "latest_need_breakdown_hours splits the newest night's WHOOP need into its parts; "
            "its from_sleep_debt is WHOOP's sleep debt going into that sleep. hours_asleep is "
            "light + deep (SWS) + REM sleep; time awake in bed is left out. Naps are not added "
            "to hours asleep, because WHOOP already takes recent naps off the next night's "
            "need. woke_on is the local date the sleep ended. Unscored sleeps are left out. "
            "Positive shortfalls mean less sleep than the need. All values are in hours."
        ),
    }
    if not complete:
        out["message"] = (
            "Not enough data: no scored main sleep in this window has both a sleep need and "
            "sleep stage totals. Try more nights."
        )
        return out

    short = [r["hours_short_without_debt"] for r in complete]
    out["summary"] = {
        "total_hours_short": _round2(sum(short)),
        "avg_hours_short": _round2(mean(short)),
        "avg_hours_needed_without_debt": _round2(
            mean(r["hours_needed_without_debt"] for r in complete)
        ),
        "avg_hours_asleep": _round2(mean(r["hours_asleep"] for r in complete)),
        "nights_meeting_whoop_need": sum(
            1 for r in complete if r["hours_short_of_whoop_need"] <= 0
        ),
        "sleep_debt_before_window_hours": _round2(complete[0]["need_parts"]["from_sleep_debt"]),
    }
    latest = next(r for r in reversed(rows) if r["need_parts"] is not None)
    out["latest_need_breakdown_hours"] = {
        "woke_on": latest["woke_on"],
        **{
            name: _round2(value)
            for name, value in latest["need_parts"].items()
            if name != "without_debt"
        },
    }
    out["nights"] = [
        {
            key: _round2(value) if key in _HOURS_FIELDS else value
            for key, value in r.items()
            if key != "need_parts"
        }
        for r in rows
    ]
    return out


# ---------------------------------------------------------------------------
# Latest recovery against the user's own baseline
# ---------------------------------------------------------------------------

# Recovery score fields compared with the baseline, their units, and the smallest standard
# deviation used for each. When the baseline days are all (nearly) the same, the real standard
# deviation is (nearly) zero and any difference at all would fall outside the usual range, so
# the range uses at least this spread. With 1.5 SD on each side, the usual range is then at
# least +/- 4.5 recovery points, 3 ms of HRV, 1.5 bpm of resting heart rate, 0.75 SpO2
# percentage points and 0.15 degrees Celsius of skin temperature wide.
BASELINE_METRICS = (
    ("recovery_score", "percent", 3.0),
    ("hrv_rmssd_milli", "milliseconds", 2.0),
    ("resting_heart_rate", "beats per minute", 1.0),
    ("spo2_percentage", "percent", 0.5),
    ("skin_temp_celsius", "degrees Celsius", 0.1),
)
# A metric needs at least this many baseline days before it is compared.
MIN_BASELINE_DAYS = 7
# The usual range is the baseline average plus or minus this many standard deviations.
USUAL_RANGE_SD = 1.5
_COMPARED = ("above_usual_range", "below_usual_range", "within_usual_range")


def compare_with_baseline(
    current: float | None, history: list[float], min_sd: float = 0.0
) -> dict[str, Any]:
    """Compare one value with a list of earlier values of the same metric.

    status is above_usual_range, below_usual_range, within_usual_range, not_enough_history
    (fewer than 7 earlier values) or no_latest_value. baseline_sd is the sample standard
    deviation of the history; sd_used is the larger of it and min_sd. The usual range is the
    average plus or minus 1.5 times sd_used, and sd_from_baseline is measured in sd_used
    (None when sd_used is 0).
    """
    out: dict[str, Any] = {
        "latest": _round2(current),
        "baseline_days_with_data": len(history),
        "baseline_avg": None,
        "baseline_sd": None,
        "min_sd": min_sd,
        "sd_used": None,
        "usual_range": None,
        "sd_from_baseline": None,
        "status": None,
    }
    if current is None:
        out["status"] = "no_latest_value"
        return out
    if len(history) < MIN_BASELINE_DAYS:
        out["status"] = "not_enough_history"
        return out
    avg = mean(history)
    sd = stdev(history)
    used = max(sd, min_sd)
    low, high = avg - USUAL_RANGE_SD * used, avg + USUAL_RANGE_SD * used
    out.update(
        {
            "baseline_avg": _round2(avg),
            "baseline_sd": _round2(sd),
            "sd_used": _round2(used),
            "usual_range": [_round2(low), _round2(high)],
            "sd_from_baseline": _round2((current - avg) / used) if used > 0 else None,
        }
    )
    if current > high:
        out["status"] = "above_usual_range"
    elif current < low:
        out["status"] = "below_usual_range"
    else:
        out["status"] = "within_usual_range"
    return out


def build_baseline_check(baseline_days: int, recovery: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare the newest scored recovery with the scored recoveries before it.

    The baseline is every scored recovery created in the `baseline_days` days before the
    newest one, not counting the newest one itself. Each metric's usual range uses at least
    its minimum standard deviation from BASELINE_METRICS, so a tiny change after a run of
    near-identical days is not flagged. When WHOOP marks the newest recovery as calibrating
    (user_calibrating), caveat says so.
    """
    timed: list[tuple[datetime, dict[str, Any]]] = []
    for record in _scored(recovery):
        moment = _parse_time(record.get("created_at"))
        if moment is not None:
            timed.append((moment, record))
    timed.sort(key=lambda item: item[0])

    min_sds = ", ".join(
        f"{name} {min_sd:g} ({unit})" for name, unit, min_sd in BASELINE_METRICS
    )
    out: dict[str, Any] = {
        "baseline_days": baseline_days,
        "latest": None,
        "metrics": {},
        "outside_usual_range": [],
        "caveat": None,
        "message": None,
        "how_to_read": (
            "Compares the newest scored recovery with your own scored recoveries from the "
            f"{baseline_days} days before it. The usual range is your baseline average plus or "
            f"minus {USUAL_RANGE_SD} times sd_used. sd_used is the baseline standard deviation "
            "(baseline_sd), but never less than a small minimum for each metric (min_sd: "
            f"{min_sds}), so a tiny change after a run of near-identical days is not flagged. "
            "sd_from_baseline is how many of sd_used the latest value is from your average "
            f"(negative means lower). A metric needs at least {MIN_BASELINE_DAYS} baseline days "
            "to be compared. When WHOOP marks the latest recovery as calibrating, caveat says "
            "so. This is a comparison with your own history, not a medical alert or diagnosis: "
            "one day outside your usual range is common and can follow travel, alcohol, a hard "
            "workout or a short night."
        ),
    }
    if not timed:
        out["message"] = "No scored recovery in this window, so there is nothing to compare."
        return out

    latest_at, latest = timed[-1]
    since = latest_at - timedelta(days=baseline_days)
    earlier = [r for moment, r in timed[:-1] if since <= moment < latest_at]
    score = latest["score"]
    out["latest"] = {
        "created_at": latest.get("created_at"),
        "cycle_id": latest.get("cycle_id"),
        "user_calibrating": score.get("user_calibrating"),
    }
    if score.get("user_calibrating") is True:
        out["caveat"] = (
            "WHOOP marks the latest recovery as calibrating: WHOOP says it does not yet have "
            "enough data to give an accurate recovery. Treat this comparison as rough until "
            "calibration ends."
        )
    for name, unit, min_sd in BASELINE_METRICS:
        history = [
            v for v in (_number(r["score"].get(name)) for r in earlier) if v is not None
        ]
        out["metrics"][name] = {
            "unit": unit,
            **compare_with_baseline(_number(score.get(name)), history, min_sd),
        }
    out["outside_usual_range"] = [
        name
        for name, entry in out["metrics"].items()
        if entry["status"] in ("above_usual_range", "below_usual_range")
    ]
    statuses = [entry["status"] for entry in out["metrics"].values()]
    if "not_enough_history" in statuses and not any(s in _COMPARED for s in statuses):
        out["message"] = (
            f"Not enough history to compare: each metric needs at least {MIN_BASELINE_DAYS} "
            f"scored days in the {baseline_days} days before the latest recovery, and this "
            f"window has {len(earlier)}. Try a longer baseline."
        )
    elif not any(s in _COMPARED for s in statuses):
        out["message"] = "The latest scored recovery has none of these values to compare."
    return out


# ---------------------------------------------------------------------------
# Sleep timing consistency
# ---------------------------------------------------------------------------

MINUTES_PER_DAY = 1440
# Fewer main sleeps than this give a message instead of a spread.
MIN_NIGHTS_FOR_TIMING = 5


def _clock(minutes: float) -> str:
    total = int(round(minutes)) % MINUTES_PER_DAY
    return f"{total // 60:02d}:{total % 60:02d}"


def _wrap(minutes: float) -> float:
    """A difference between two clock times, in minutes, moved into -720 to 720."""
    return (minutes + MINUTES_PER_DAY / 2) % MINUTES_PER_DAY - MINUTES_PER_DAY / 2


def clock_spread(minutes: list[float]) -> dict[str, Any] | None:
    """Average and spread of times of day, given as minutes after local midnight.

    The clock is treated as a circle, so 23:30 and 00:30 average to 00:00, not 12:00.
    spread_minutes is the standard deviation (root mean square) of each time's distance from
    that average; earliest and latest are the times furthest before and after it.
    """
    if not minutes:
        return None
    angles = [m / MINUTES_PER_DAY * 2 * pi for m in minutes]
    y = sum(sin(a) for a in angles) / len(angles)
    x = sum(cos(a) for a in angles) / len(angles)
    if hypot(x, y) < 1e-9:
        return None  # spread evenly around the clock: no meaningful average
    average = (atan2(y, x) / (2 * pi) * MINUTES_PER_DAY) % MINUTES_PER_DAY
    gaps = [_wrap(m - average) for m in minutes]
    return {
        "avg": _clock(average),
        "spread_minutes": round(sqrt(sum(g * g for g in gaps) / len(gaps))),
        "earliest": _clock(average + min(gaps)),
        "latest": _clock(average + max(gaps)),
        "range_minutes": round(max(gaps) - min(gaps)),
    }


def _minutes_after_midnight(moment: datetime) -> float:
    return moment.hour * 60 + moment.minute + moment.second / 60


def build_sleep_timing(nights: int, sleep: list[dict[str, Any]]) -> dict[str, Any]:
    """How regular sleep start and end times are over the newest N main sleeps."""
    rows: list[dict[str, Any]] = []
    starts: list[float] = []
    ends: list[float] = []
    utc_nights = 0
    for record in _main_sleeps(sleep, nights):
        offset = record.get("timezone_offset")
        start, start_ok = local_time(record.get("start"), offset)
        end, _ = local_time(record.get("end"), offset)
        if start is None or end is None:
            continue
        if not start_ok:
            utc_nights += 1
        starts.append(_minutes_after_midnight(start))
        ends.append(_minutes_after_midnight(end))
        rows.append(
            {
                "woke_on": end.date().isoformat(),
                "sleep_start": _clock(starts[-1]),
                "sleep_end": _clock(ends[-1]),
                "timezone_offset": offset if start_ok else "UTC (no usable offset)",
            }
        )

    out: dict[str, Any] = {
        "nights_requested": nights,
        "nights_with_data": len(rows),
        "nights_in_utc": utc_nights,
        "sleep_start": None,
        "sleep_end": None,
        "nights": [],
        "message": None,
        "how_to_read": (
            "Times are local clock times (24-hour HH:MM) at each sleep, from the record's "
            "timezone_offset; nights without one use UTC and are counted in nights_in_utc. "
            "sleep_start and sleep_end are the start and end bounds of each main sleep, so they "
            "include time awake in bed. avg is the average clock time, treating the clock as a "
            "circle so times either side of midnight average correctly. spread_minutes is the "
            "standard deviation of each night's distance from that average: smaller means more "
            "regular. Naps and unscored sleeps are left out."
        ),
    }
    if len(rows) < MIN_NIGHTS_FOR_TIMING:
        out["message"] = (
            f"Not enough data: timing needs at least {MIN_NIGHTS_FOR_TIMING} scored main "
            f"sleeps, and this window has {len(rows)}. Try more nights."
        )
        return out
    out["sleep_start"] = clock_spread(starts)
    out["sleep_end"] = clock_spread(ends)
    out["nights"] = rows
    return out


# ---------------------------------------------------------------------------
# Workouts by sport
# ---------------------------------------------------------------------------

MS_PER_MINUTE = 60_000
# WHOOP's heart rate zones, as a workout's score.zone_durations names them: zone_<name>_milli.
HR_ZONES = ("zero", "one", "two", "three", "four", "five")


def _workout_minutes(record: dict[str, Any]) -> float | None:
    """Minutes from a workout's start to its end. None if either is missing or unusable."""
    start = _parse_time(record.get("start"))
    end = _parse_time(record.get("end"))
    if start is None or end is None or end < start:
        return None
    return (end - start).total_seconds() / 60


def _zone_minutes(score: dict[str, Any]) -> dict[str, float] | None:
    """Minutes in each heart rate zone. None if the score has no zone duration at all."""
    zones = score.get("zone_durations")
    if not isinstance(zones, dict):
        return None
    millis = {name: _number(zones.get(f"zone_{name}_milli")) for name in HR_ZONES}
    if all(value is None for value in millis.values()):
        return None
    return {f"zone_{name}": (value or 0.0) / MS_PER_MINUTE for name, value in millis.items()}


def _sum(values: list[float]) -> float | None:
    return _round(sum(values)) if values else None


def _workout_group(workouts: list[dict[str, Any]]) -> dict[str, Any]:
    """Count, minutes, strain, kilojoules and zone minutes for a list of scored workouts.

    Each total and average covers the workouts that have that value, and is None when none has.
    """
    minutes = [m for m in (_workout_minutes(r) for r in workouts) if m is not None]
    strains = [v for v in (_number(r["score"].get("strain")) for r in workouts) if v is not None]
    kilojoules = [
        v for v in (_number(r["score"].get("kilojoule")) for r in workouts) if v is not None
    ]
    zones = [z for z in (_zone_minutes(r["score"]) for r in workouts) if z is not None]
    return {
        "count": len(workouts),
        "total_minutes": _sum(minutes),
        "avg_minutes": _round(_avg(minutes)),
        "total_strain": _sum(strains),
        "avg_strain": _round(_avg(strains)),
        "total_kilojoule": _sum(kilojoules),
        "zone_minutes": (
            {name: _round(sum(z[name] for z in zones)) for name in zones[0]} if zones else None
        ),
    }


def build_workout_breakdown(days: int, workouts: list[dict[str, Any]]) -> dict[str, Any]:
    """Scored workouts grouped by sport, with totals across all sports.

    A workout's sport is its sport_name, or "unknown" without one. Sports come most workouts
    first, then most minutes, then by name. Unscored workouts (no score, or a score_state other
    than SCORED) are left out and counted in unscored_skipped.
    """
    scored = _scored(workouts)
    by_sport: dict[str, list[dict[str, Any]]] = {}
    for record in scored:
        name = record.get("sport_name")
        by_sport.setdefault(name if isinstance(name, str) and name else "unknown", []).append(
            record
        )
    groups = [(sport, _workout_group(records)) for sport, records in by_sport.items()]
    groups.sort(key=lambda item: (-item[1]["count"], -(item[1]["total_minutes"] or 0), item[0]))
    out: dict[str, Any] = {
        "window_days": days,
        "unscored_skipped": len(workouts) - len(scored),
        "totals": _workout_group(scored),
        "by_sport": dict(groups),
        "message": None,
        "how_to_read": (
            "by_sport has one entry per sport (WHOOP's sport_name, 'unknown' when missing), "
            "most workouts first; totals covers every sport. Minutes run from each workout's "
            "start to its end. Strain is each workout's own strain on WHOOP's 0-21 scale: "
            "avg_strain is the average per workout, and total_strain adds them up, which is not "
            "WHOOP's day strain. total_kilojoule adds up the workouts' kilojoule values. "
            "zone_minutes adds up the minutes in each of WHOOP's heart rate zones, zone_zero to "
            "zone_five, from each workout's zone_durations, so it need not match total_minutes. "
            "Each total and average leaves out workouts that lack that value, and is null when "
            "none has it. Unscored workouts are left out and counted in unscored_skipped."
        ),
    }
    if not scored:
        out["message"] = (
            f"No scored workouts in the last {days} days, so there is nothing to break down. "
            "Try a longer window."
        )
    return out


# ---------------------------------------------------------------------------
# Time in each sleep stage
# ---------------------------------------------------------------------------

# The stages in a sleep's score.stage_summary, each a total in milliseconds, and the names used
# for them here. WHOOP's API reference calls the second one Slow Wave Sleep (SWS); this summary
# calls it deep, as get_recent_sleep's description does.
SLEEP_STAGES = (
    ("light", "total_light_sleep_time_milli"),
    ("deep", "total_slow_wave_sleep_time_milli"),
    ("rem", "total_rem_sleep_time_milli"),
    ("awake", "total_awake_time_milli"),
)


def _minutes(value: Any) -> float | None:
    millis = _number(value)
    return millis / MS_PER_MINUTE if millis is not None else None


def _share(part: float | None, whole: float | None) -> float | None:
    """part as a percent of whole. None without both, or when whole is not above zero."""
    if part is None or whole is None or whole <= 0:
        return None
    return 100 * part / whole


def sleep_stage_row(record: dict[str, Any]) -> dict[str, Any]:
    """Stage minutes and shares for one scored sleep, unrounded.

    in_bed_minutes and each <stage>_minutes come from score.stage_summary, and each <stage>_pct
    is that stage's minutes as a percent of time in bed. sleep_cycles, disturbances and
    sleep_efficiency_percentage are WHOOP's own values, a count staying an int. Anything the
    record lacks is None. woke_on is the local date the sleep ended, from the record's
    timezone_offset (UTC without one).
    """
    score = record["score"]
    stages = score.get("stage_summary")
    stages = stages if isinstance(stages, dict) else {}
    in_bed = _minutes(stages.get("total_in_bed_time_milli"))
    minutes = {name: _minutes(stages.get(field)) for name, field in SLEEP_STAGES}
    woke, _ = local_time(record.get("end"), record.get("timezone_offset"))
    cycles = stages.get("sleep_cycle_count")
    disturbances = stages.get("disturbance_count")
    return {
        "sleep_id": record.get("id"),
        "woke_on": woke.date().isoformat() if woke is not None else None,
        "in_bed_minutes": in_bed,
        **{f"{name}_minutes": value for name, value in minutes.items()},
        **{f"{name}_pct": _share(value, in_bed) for name, value in minutes.items()},
        "sleep_cycles": cycles if _number(cycles) is not None else None,
        "disturbances": disturbances if _number(disturbances) is not None else None,
        "sleep_efficiency_percentage": _number(score.get("sleep_efficiency_percentage")),
    }


def _has_stages(row: dict[str, Any]) -> bool:
    """Time in bed above zero and every stage's minutes present."""
    return (row["in_bed_minutes"] or 0) > 0 and all(
        row[f"{name}_minutes"] is not None for name, _ in SLEEP_STAGES
    )


def _stage_average(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Averages per night over rows that all pass _has_stages.

    Each <stage>_pct is the stage's share of all the rows' time in bed together, which is the
    average minutes in that stage as a percent of the average minutes in bed.
    """
    in_bed = sum(r["in_bed_minutes"] for r in rows)
    out: dict[str, Any] = {"in_bed_minutes": _round(in_bed / len(rows))}
    for name, _ in SLEEP_STAGES:
        out[f"{name}_minutes"] = _round(mean(r[f"{name}_minutes"] for r in rows))
    for name, _ in SLEEP_STAGES:
        out[f"{name}_pct"] = _round(_share(sum(r[f"{name}_minutes"] for r in rows), in_bed))
    for name in ("sleep_cycles", "disturbances", "sleep_efficiency_percentage"):
        out[name] = _round(_avg(r[name] for r in rows))
    return out


def build_sleep_stages(nights: int, sleep: list[dict[str, Any]]) -> dict[str, Any]:
    """Minutes and shares of time in bed in each sleep stage over the newest N main sleeps.

    Naps and unscored main sleeps are left out and counted over the same span as the nights
    shown: from the start of the oldest night shown onwards, or the whole list when no night
    is shown.
    """
    main = _main_sleeps(sleep, nights)
    rows = [sleep_stage_row(record) for record in main]
    complete = [r for r in rows if _has_stages(r)]
    since = _timestamp(main[0]) if main else ""
    span = [r for r in sleep if _timestamp(r) >= since]
    main_in_span = [r for r in span if not r.get("nap")]
    out: dict[str, Any] = {
        "nights_requested": nights,
        "nights_with_data": len(complete),
        "unscored_skipped": len(main_in_span) - len(_scored(main_in_span)),
        "naps_left_out": len(span) - len(main_in_span),
        "average": _stage_average(complete) if complete else None,
        "nights": [
            {key: _round(value) if isinstance(value, float) else value for key, value in r.items()}
            for r in rows
        ],
        "message": None,
        "how_to_read": (
            "One row per main sleep, oldest first, from WHOOP's stage totals for that sleep: "
            "in_bed_minutes is WHOOP's time in bed, and light_minutes, deep_minutes (WHOOP's "
            "slow wave sleep, SWS), rem_minutes and awake_minutes are the time in each stage. "
            "light_pct, deep_pct, rem_pct and awake_pct are each stage's share of time in bed, "
            "in percent; they need not add up to exactly 100, because WHOOP's time in bed need "
            "not equal the four stages added up. sleep_cycles and disturbances are WHOOP's "
            "counts for the sleep, and sleep_efficiency_percentage is WHOOP's share of time in "
            "bed spent asleep. average covers the nights_with_data nights that have time in bed "
            "and every stage: minutes and counts per night, and each stage's share of all their "
            "time in bed together. woke_on is the local date the sleep ended. Naps are left out "
            "and counted in naps_left_out, and unscored main sleeps in unscored_skipped, over "
            "the same span as the nights shown. Minutes, percentages and averages are rounded "
            "to one decimal place."
        ),
    }
    if not complete:
        out["message"] = (
            "Not enough data: no scored main sleep in this window has time in bed and sleep "
            "stage totals. Try more nights."
        )
    return out
