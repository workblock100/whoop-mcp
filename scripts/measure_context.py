"""Measure how much less an AI client reads when it uses the summary tools.

For a 30-day and a 90-day question, this compares two ways to answer it:

* the raw list tools (get_recent_recovery, get_recent_sleep, get_recent_cycles,
  get_recent_workouts), which return one WHOOP API page of up to 25 records per call, so
  the client pages through the window and reads every record;
* get_trends and get_weekly_summary, which page through the same window on the server and
  return one compact summary. Their output here comes from the real functions in
  whoop_mcp/summary.py.

A separate line does the same for workouts alone: get_recent_workouts against
get_workout_breakdown (build_workout_breakdown in whoop_mcp/summary.py).

The data is invented: a fixed-seed dataset shaped like WHOOP API v2 collection responses
(field names and decimal places follow the response samples at developer.whoop.com/api).
Nothing here touches the network or real health data. Standard library only.

Usage:
    python scripts/measure_context.py                           # print the markdown report
    python scripts/measure_context.py --check docs/why-summaries.md
    python scripts/measure_context.py --write docs/why-summaries.md

--check exits with status 1 if the report between the markers in that file differs from
what this script prints now. --write replaces the report between the markers.
"""
from __future__ import annotations

import argparse
import base64
import difflib
import json
import random
import sys
import uuid
from datetime import date, datetime, time, timedelta, timezone
from math import ceil
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from whoop_mcp.summary import (  # noqa: E402  (needs the path set above)
    build_trends,
    build_weekly_summary,
    build_workout_breakdown,
    iso_week_start,
    week_starts,
)

# WHOOP caps collection pages at 25 records (the `limit` parameter is at most 25).
PAGE_SIZE = 25
# The fixed "now" of the invented dataset, and how far back it goes.
NOW = datetime(2026, 4, 30, 20, 0, tzinfo=timezone.utc)
MAX_DAYS = 90
WINDOWS = (30, 90)
SEED = 20260430
USER_ID = 10129
TIMEZONE_OFFSET = "-05:00"
BYTES_PER_TOKEN = 4

START_MARKER = "<!-- measure_context:start -->"
END_MARKER = "<!-- measure_context:end -->"

# Which raw collections each question needs. get_trends and get_weekly_summary always
# fetch all four on the server and return one summary, whatever the question.
QUESTIONS = (
    ("Recovery, sleep, strain and workouts", ("recovery", "sleep", "cycle", "workout")),
    ("Sleep only", ("sleep",)),
    ("Recovery only", ("recovery",)),
)
# Short names for the list tools in the table: recovery = get_recent_recovery and so on.
SHORT_NAME = {"recovery": "recovery", "sleep": "sleep", "cycle": "cycles", "workout": "workouts"}

# Placeholder sport ids: only the field's presence and size matter here.
SPORTS = (
    ("running", 0, True),
    ("cycling", 1, True),
    ("walking", 63, True),
    ("weightlifting", 45, False),
    ("functional-fitness", 48, False),
)

HOUR_MS = 3_600_000
MINUTE_MS = 60_000


# ---------------------------------------------------------------------------
# The invented dataset
# ---------------------------------------------------------------------------


def stamp(moment: datetime) -> str:
    """WHOOP's timestamp format: UTC with milliseconds, e.g. 2026-04-30T03:41:07.123Z.

    Nothing in the dataset is stamped later than NOW.
    """
    moment = min(moment, NOW).astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def between(rng: random.Random, low: float, high: float) -> float:
    return low + (high - low) * rng.random()


def make_uuid(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def split_ms(total: int, weights: list[float]) -> list[int]:
    """Split a duration in milliseconds into parts that add up to it exactly."""
    scale = sum(weights)
    parts = [int(total * w / scale) for w in weights[:-1]]
    return parts + [total - sum(parts)]


def sleep_score(rng: random.Random, in_bed_ms: int, nap: bool) -> dict[str, Any]:
    awake = int(in_bed_ms * between(rng, 0.04, 0.12))
    asleep = in_bed_ms - awake
    light, deep, rem = split_ms(
        asleep, [between(rng, 0.48, 0.56), between(rng, 0.16, 0.24), between(rng, 0.20, 0.27)]
    )
    return {
        "stage_summary": {
            "total_in_bed_time_milli": in_bed_ms,
            "total_awake_time_milli": awake,
            "total_no_data_time_milli": 0,
            "total_light_sleep_time_milli": light,
            "total_slow_wave_sleep_time_milli": deep,
            "total_rem_sleep_time_milli": rem,
            "sleep_cycle_count": 1 if nap else int(between(rng, 3, 7)),
            "disturbance_count": int(between(rng, 0, 3) if nap else between(rng, 4, 18)),
        },
        "sleep_needed": {
            "baseline_milli": int(between(rng, 7.4, 7.8) * HOUR_MS),
            "need_from_sleep_debt_milli": int(between(rng, 0, 1.2) * HOUR_MS),
            "need_from_recent_strain_milli": int(between(rng, 0, 0.5) * HOUR_MS),
            "need_from_recent_nap_milli": -int(between(rng, 0, 0.5) * HOUR_MS) if nap else 0,
        },
        "respiratory_rate": round(between(rng, 14.5, 16.5), 8),
        "sleep_performance_percentage": int(
            between(rng, 20, 45) if nap else between(rng, 62, 100)
        ),
        "sleep_consistency_percentage": int(between(rng, 55, 92)),
        "sleep_efficiency_percentage": round(asleep / in_bed_ms * 100, 8),
    }


def workout_record(rng: random.Random, start: datetime) -> dict[str, Any]:
    name, sport_id, has_distance = SPORTS[int(rng.random() * len(SPORTS))]
    minutes = between(rng, 25, 90)
    end = start + timedelta(minutes=minutes)
    total_ms = int(minutes * MINUTE_MS)
    zones = split_ms(
        total_ms,
        [
            between(rng, 0.02, 0.08),
            between(rng, 0.20, 0.35),
            between(rng, 0.20, 0.35),
            between(rng, 0.10, 0.25),
            between(rng, 0.03, 0.12),
            between(rng, 0.00, 0.05),
        ],
    )
    score: dict[str, Any] = {
        "strain": round(between(rng, 6, 16), 4),
        "average_heart_rate": int(between(rng, 110, 150)),
        "max_heart_rate": int(between(rng, 150, 185)),
        "kilojoule": round(between(rng, 600, 3200), 11),
        "percent_recorded": 100,
    }
    if has_distance:
        score["distance_meter"] = round(between(rng, 1500, 25000), 8)
        score["altitude_gain_meter"] = round(between(rng, 0, 250), 11)
        score["altitude_change_meter"] = round(between(rng, -5, 5), 15)
    score["zone_durations"] = dict(
        zip(
            ("zone_zero_milli", "zone_one_milli", "zone_two_milli",
             "zone_three_milli", "zone_four_milli", "zone_five_milli"),
            zones,
            strict=False,
        )
    )
    created = end + timedelta(minutes=between(rng, 1, 20))
    return {
        "id": make_uuid(rng),
        "v1_id": int(between(rng, 1_000_000, 9_000_000)),
        "user_id": USER_ID,
        "created_at": stamp(created),
        "updated_at": stamp(created + timedelta(minutes=between(rng, 0, 30))),
        "start": stamp(start),
        "end": stamp(end),
        "timezone_offset": TIMEZONE_OFFSET,
        "sport_name": name,
        "score_state": "SCORED",
        "score": score,
        "sport_id": sport_id,
    }


def build_dataset() -> dict[str, list[dict[str, Any]]]:
    """MAX_DAYS days of cycles, main sleeps, recoveries, naps and workouts, oldest first."""
    rng = random.Random(SEED)
    cycles: list[dict[str, Any]] = []
    sleeps: list[dict[str, Any]] = []
    recoveries: list[dict[str, Any]] = []
    workouts: list[dict[str, Any]] = []

    for index in range(MAX_DAYS):
        day = NOW.date() - timedelta(days=MAX_DAYS - 1 - index)
        # Falls asleep between 22:30 and 00:00 local time (UTC-5), which is 03:30-05:00 UTC.
        sleep_start = datetime.combine(day, time(3, 30), tzinfo=timezone.utc) + timedelta(
            minutes=between(rng, 0, 90), seconds=between(rng, 0, 59)
        )
        in_bed_ms = int(between(rng, 6.3, 9.0) * HOUR_MS)
        sleep_end = sleep_start + timedelta(milliseconds=in_bed_ms)
        # About one night in 30 can't be scored; WHOOP then sends no score object.
        scorable = rng.random() >= 1 / 30

        cycle_id = 1_200_000 + index
        sleep_id = make_uuid(rng)
        sleep: dict[str, Any] = {
            "id": sleep_id,
            "cycle_id": cycle_id,
            "v1_id": 3_400_000 + index,
            "user_id": USER_ID,
            "created_at": stamp(sleep_end + timedelta(minutes=between(rng, 2, 20))),
            "updated_at": stamp(sleep_end + timedelta(minutes=between(rng, 20, 60))),
            "start": stamp(sleep_start),
            "end": stamp(sleep_end),
            "timezone_offset": TIMEZONE_OFFSET,
            "nap": False,
            "score_state": "SCORED" if scorable else "UNSCORABLE",
        }
        if scorable:
            sleep["score"] = sleep_score(rng, in_bed_ms, nap=False)
        sleeps.append(sleep)

        recovery_at = sleep_end + timedelta(minutes=between(rng, 5, 30))
        recovery: dict[str, Any] = {
            "cycle_id": cycle_id,
            "sleep_id": sleep_id,
            "user_id": USER_ID,
            "created_at": stamp(recovery_at),
            "updated_at": stamp(recovery_at + timedelta(minutes=between(rng, 0, 15))),
            "score_state": "SCORED" if scorable else "UNSCORABLE",
        }
        if scorable:
            recovery["score"] = {
                "user_calibrating": False,
                "recovery_score": int(between(rng, 18, 98)),
                "resting_heart_rate": int(between(rng, 47, 62)),
                "hrv_rmssd_milli": round(between(rng, 32, 105), 6),
                "spo2_percentage": round(between(rng, 94.5, 98.5), 4),
                "skin_temp_celsius": round(between(rng, 33.0, 34.6), 1),
            }
        recoveries.append(recovery)

        # A WHOOP cycle runs from falling asleep to the next time you fall asleep. The
        # newest one is still open (no end) and is scored with the strain so far.
        cycles.append(
            {
                "id": cycle_id,
                "user_id": USER_ID,
                "created_at": stamp(sleep_start + timedelta(minutes=between(rng, 1, 10))),
                "updated_at": stamp(sleep_start + timedelta(hours=between(rng, 12, 20))),
                "start": stamp(sleep_start),
                "end": None,
                "timezone_offset": TIMEZONE_OFFSET,
                "score_state": "SCORED",
                "score": {
                    "strain": round(between(rng, 5, 19), 7),
                    "kilojoule": round(between(rng, 7000, 14000), 3),
                    "average_heart_rate": int(between(rng, 58, 78)),
                    "max_heart_rate": int(between(rng, 130, 185)),
                },
            }
        )
        if index:
            cycles[-2]["end"] = cycles[-1]["start"]

        # Workouts on about two days in three, sometimes two in a day (07:00-18:00 local).
        count = (1 if rng.random() < 0.65 else 0) + (1 if rng.random() < 0.12 else 0)
        for _ in range(count):
            start = datetime.combine(day, time(12, 0), tzinfo=timezone.utc) + timedelta(
                minutes=between(rng, 0, 660), seconds=between(rng, 0, 59)
            )
            record = workout_record(rng, start)
            if record["end"] < stamp(NOW):  # stamp() caps at NOW, so this keeps finished ones
                workouts.append(record)

        # A nap on about one day in eight (13:00-16:00 local).
        if rng.random() < 0.12:
            nap_start = datetime.combine(day, time(18, 0), tzinfo=timezone.utc) + timedelta(
                minutes=between(rng, 0, 180)
            )
            nap_ms = int(between(rng, 20, 50) * MINUTE_MS)
            nap_end = nap_start + timedelta(milliseconds=nap_ms)
            if nap_end < NOW:
                sleeps.append(
                    {
                        "id": make_uuid(rng),
                        "cycle_id": cycle_id,
                        "v1_id": 5_600_000 + index,
                        "user_id": USER_ID,
                        "created_at": stamp(nap_end + timedelta(minutes=between(rng, 2, 20))),
                        "updated_at": stamp(nap_end + timedelta(minutes=between(rng, 20, 60))),
                        "start": stamp(nap_start),
                        "end": stamp(nap_end),
                        "timezone_offset": TIMEZONE_OFFSET,
                        "nap": True,
                        "score_state": "SCORED",
                        "score": sleep_score(rng, nap_ms, nap=True),
                    }
                )

    return {"recovery": recoveries, "sleep": sleeps, "cycle": cycles, "workout": workouts}


def in_window(records: list[dict[str, Any]], days: int) -> list[dict[str, Any]]:
    """Records of the last `days` days, newest first, as WHOOP's collections return them."""
    since = NOW - timedelta(days=days)

    def moment(record: dict[str, Any]) -> datetime:
        text = record.get("start") or record["created_at"]
        return datetime.fromisoformat(text.replace("Z", "+00:00"))

    kept = [r for r in records if since < moment(r) <= NOW]
    return sorted(kept, key=moment, reverse=True)


# ---------------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------------


def json_bytes(value: Any, indent: int | None = None) -> int:
    """Size of the value as JSON text in UTF-8 bytes: compact, or indented if asked."""
    separators = (",", ":") if indent is None else (",", ": ")
    text = json.dumps(value, indent=indent, separators=separators, ensure_ascii=False)
    return len(text.encode("utf-8"))


def pages(collection: str, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The pages a list tool returns for these records: 25 records each plus next_token.

    Even an empty window takes one call, which returns an empty page.
    """
    out = []
    count = max(1, ceil(len(records) / PAGE_SIZE))
    for number in range(count):
        token = None
        if number + 1 < count:
            raw = f"{collection}:{USER_ID}:{number + 1}".encode()
            token = base64.urlsafe_b64encode(raw).decode().rstrip("=")
        chunk = records[number * PAGE_SIZE:(number + 1) * PAGE_SIZE]
        out.append({"records": chunk, "next_token": token})
    return out


def weeks_touching(days: int) -> list[date]:
    """Mondays of every ISO week that the last `days` days touch, oldest first."""
    first = (NOW - timedelta(days=days)).date()
    count = (iso_week_start(NOW.date()) - iso_week_start(first)).days // 7 + 1
    return week_starts(count, NOW.date())


def tokens(size: int) -> int:
    return round(size / BYTES_PER_TOKEN)


def cell(size: int) -> str:
    return f"{size:,} (~{tokens(size):,})"


def ratio(raw: int, summary: int) -> str:
    return f"{raw / summary:.1f}x"


def report() -> str:
    data = build_dataset()
    lines = [
        f"Synthetic dataset: seed {SEED}, \"now\" is {stamp(NOW)}, "
        f"pages of {PAGE_SIZE} records, ~tokens = bytes / {BYTES_PER_TOKEN} (a rough estimate).",
        "",
        "| Window | Cycles | Recoveries | Sleeps (of which naps) | Workouts | Unscored records |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    windows: dict[int, dict[str, list[dict[str, Any]]]] = {}
    for days in WINDOWS:
        windows[days] = {name: in_window(records, days) for name, records in data.items()}
        w = windows[days]
        naps = sum(1 for r in w["sleep"] if r.get("nap"))
        unscored = sum(1 for rs in w.values() for r in rs if r.get("score_state") != "SCORED")
        lines.append(
            f"| {days} days | {len(w['cycle'])} | {len(w['recovery'])} | "
            f"{len(w['sleep'])} ({naps}) | {len(w['workout'])} | {unscored} |"
        )

    longest = windows[max(WINDOWS)]
    sizes = ", ".join(
        f"{SHORT_NAME[name]} {round(sum(json_bytes(r) for r in rs) / len(rs)):,}"
        for name, rs in longest.items()
        if rs
    )
    lines += [
        "",
        f"Average bytes per record as compact JSON ({max(WINDOWS)}-day window): {sizes}.",
    ]

    lines += [
        "",
        "| Question | Window | List-tool calls (API pages) | Raw list output: bytes (~tokens) "
        "| get_trends: bytes (~tokens) | get_weekly_summary: weeks, bytes (~tokens) "
        "| Raw / get_trends | Raw / get_weekly_summary |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for label, collections in QUESTIONS:
        for days in WINDOWS:
            w = windows[days]
            raw_pages = {c: pages(c, w[c]) for c in collections}
            calls = ", ".join(f"{SHORT_NAME[c]} {len(raw_pages[c])}" for c in collections)
            total_calls = sum(len(p) for p in raw_pages.values())
            raw = sum(json_bytes(page) for p in raw_pages.values() for page in p)

            trends = json_bytes(
                build_trends(
                    days,
                    recovery=w["recovery"],
                    sleep=w["sleep"],
                    cycles=w["cycle"],
                    workouts=w["workout"],
                )
            )
            mondays = weeks_touching(days)
            weekly = json_bytes(
                build_weekly_summary(
                    recovery=w["recovery"],
                    sleep=w["sleep"],
                    cycles=w["cycle"],
                    workouts=w["workout"],
                    starts=mondays,
                )
            )
            calls_cell = f"{total_calls} ({calls})"
            lines.append(
                f"| {label} | {days} days | {calls_cell} | {cell(raw)} | {cell(trends)} "
                f"| {len(mondays)} weeks, {cell(weekly)} | {ratio(raw, trends)} "
                f"| {ratio(raw, weekly)} |"
            )
    # Workouts alone: every get_recent_workouts page against one get_workout_breakdown result.
    by_sport = []
    for days in WINDOWS:
        workouts = windows[days]["workout"]
        raw_pages = pages("workout", workouts)
        raw = sum(json_bytes(page) for page in raw_pages)
        breakdown = json_bytes(build_workout_breakdown(days, workouts=workouts))
        by_sport.append(
            f"{days} days: {len(raw_pages)} list-tool calls, raw {raw:,} bytes "
            f"(~{tokens(raw):,} tokens), get_workout_breakdown {breakdown:,} bytes "
            f"(~{tokens(breakdown):,} tokens), {ratio(raw, breakdown)}"
        )
    lines += [
        "",
        "Workouts by sport (time, strain, kilojoules and heart rate zones), compact JSON: "
        + "; ".join(by_sport) + ".",
    ]
    # How much the comparison moves if the client gets JSON indented by 2 spaces instead.
    indented = []
    for days in WINDOWS:
        w = windows[days]
        raw = sum(json_bytes(page, 2) for c in w for page in pages(c, w[c]))
        trends = json_bytes(
            build_trends(
                days, recovery=w["recovery"], sleep=w["sleep"], cycles=w["cycle"],
                workouts=w["workout"],
            ),
            2,
        )
        indented.append(
            f"{days} days: raw {raw:,} bytes, get_trends {trends:,} bytes ({ratio(raw, trends)})"
        )
    lines += [
        "",
        "Same first question with JSON indented by 2 spaces instead of compact: "
        + "; ".join(indented) + ".",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Keeping docs/why-summaries.md in step
# ---------------------------------------------------------------------------


def split_doc(text: str, path: Path) -> tuple[str, str, str]:
    start = text.find(START_MARKER)
    end = text.find(END_MARKER)
    if start == -1 or end == -1 or end < start:
        raise SystemExit(f"{path}: missing {START_MARKER} ... {END_MARKER} markers")
    head = text[: start + len(START_MARKER)]
    body = text[start + len(START_MARKER):end]
    return head, body, text[end:]


def block(output: str) -> str:
    return f"\n\n{output}\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", type=Path, metavar="FILE",
                       help="fail if the report in FILE differs from the current output")
    group.add_argument("--write", type=Path, metavar="FILE",
                       help="replace the report in FILE with the current output")
    args = parser.parse_args(argv)

    output = report()
    if args.check is None and args.write is None:
        sys.stdout.write(output)
        return 0

    path = args.check or args.write
    text = path.read_text(encoding="utf-8")
    head, body, tail = split_doc(text, path)
    wanted = block(output)
    if args.write is not None:
        path.write_text(head + wanted + tail, encoding="utf-8")
        print(f"Updated the report in {path}.")
        return 0
    if body == wanted:
        print(f"{path} matches the script output.")
        return 0
    diff = difflib.unified_diff(
        body.splitlines(keepends=True),
        wanted.splitlines(keepends=True),
        fromfile=f"{path} (current)",
        tofile="scripts/measure_context.py (expected)",
    )
    sys.stdout.writelines(diff)
    print(
        f"\n{path} is out of date. Run: python scripts/measure_context.py --write {path}",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
