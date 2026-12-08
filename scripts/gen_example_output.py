#!/usr/bin/env python3
"""Write docs/example-output.md: what three summary tools return for a made-up account.

Every record below is invented by the formulas in this file. No real person's data is used
and no WHOOP API is called. The fake records go straight into the functions the tools call
(build_weekly_summary, build_trends and build_strain_vs_next_night in whoop_mcp/summary.py),
over each tool's default window, so the tables show the real output of the real code.

Usage:
    python scripts/gen_example_output.py          # rewrite docs/example-output.md
    python scripts/gen_example_output.py --check  # exit 1 if the committed page is out of date

Standard library only, so it runs without installing anything.
"""
from __future__ import annotations

import argparse
import difflib
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from whoop_mcp.summary import (  # noqa: E402
    build_strain_vs_next_night,
    build_trends,
    build_weekly_summary,
    week_starts,
)

PAGE = ROOT / "docs" / "example-output.md"
HOUR_MS = 3_600_000

# The made-up account: nine weeks of days, Monday September 28 to Sunday November 29, 2026.
FIRST_DAY = date(2026, 9, 28)
DAYS = 63
# "Now" for the tool windows: Sunday evening, November 29, 2026.
NOW = datetime(2026, 11, 29, 21, 0, tzinfo=timezone.utc)

# Day strain by weekday, Monday first, before the small wobble added per day.
WEEKLY_STRAIN = (13.8, 9.6, 16.4, 8.2, 12.5, 17.1, 6.8)
# Workout on a weekday: (sport, workout strain below the day strain).
WEEKLY_WORKOUT = {
    0: ("functional-fitness", 2.6),
    2: ("running", 2.2),
    4: ("cycling", 2.9),
    5: ("running", 2.4),
    6: ("yoga", 2.0),
}
NAP_DAYS = {20, 48}
UNSCORED_RECOVERY_DAY = 45
# A day with no records at all, as if the strap was off.
OFF_DAY = 30
# Two busier weeks: a little less sleep, lower recovery, no Friday ride.
BUSY_DAYS = range(35, 49)


def wobble(day: int, step: int, period: int) -> int:
    """A repeating, centered whole number, so the made-up series isn't a flat line."""
    return (day * step) % period - period // 2


def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def fake_id(kind: int, day: int) -> str:
    return f"00000000-0000-4000-{kind}000-{day:012d}"


def made_up_records() -> dict[str, list[dict]]:
    """Cycles, sleep, recovery and workouts for the made-up account, in WHOOP's v2 shape."""
    strains = [
        round(WEEKLY_STRAIN[(FIRST_DAY + timedelta(days=d)).weekday()]
              + 0.25 * wobble(d, 7, 5) + 0.01 * d, 1)
        for d in range(DAYS)
    ]
    starts = [
        datetime.combine(FIRST_DAY + timedelta(days=d), time(4, (d * 17) % 50), tzinfo=timezone.utc)
        for d in range(DAYS)
    ]
    cycles, sleep, recovery, workouts = [], [], [], []
    for d in range(DAYS):
        if d == OFF_DAY:
            continue
        day = FIRST_DAY + timedelta(days=d)
        strain = strains[d]
        before = strains[d - 1] if d else 12.0
        busy = d in BUSY_DAYS

        cycles.append({
            "id": 1000 + d,
            "start": stamp(starts[d]),
            "end": stamp(starts[d + 1]) if d + 1 < DAYS else None,
            "score_state": "SCORED",
            "score": {"strain": strain, "kilojoule": int(7600 + 210 * (strain - 10))},
        })

        # The main sleep that opens this cycle, so it is the night after the previous day.
        hours = 7.3 + 0.03 * (before - 12) + 0.12 * wobble(d, 4, 11) - (0.4 if busy else 0)
        sleep_end = starts[d] + timedelta(hours=hours + 0.6)
        sleep.append({
            "id": fake_id(8, d),
            "cycle_id": 1000 + d,
            "start": stamp(starts[d]),
            "end": stamp(sleep_end),
            "nap": False,
            "score_state": "SCORED",
            "score": {
                "stage_summary": {
                    "total_light_sleep_time_milli": round(hours * 0.52 * HOUR_MS),
                    "total_slow_wave_sleep_time_milli": round(hours * 0.22 * HOUR_MS),
                    "total_rem_sleep_time_milli": round(hours * 0.26 * HOUR_MS),
                },
                "sleep_performance_percentage": min(100, round(hours / 8.1 * 100)),
                "sleep_efficiency_percentage": round(89 + 0.7 * wobble(d, 4, 7), 1),
                "sleep_consistency_percentage": 74 + wobble(d, 6, 11),
                "respiratory_rate": round(14.8 + 0.1 * wobble(d, 1, 5), 1),
            },
        })
        if d in NAP_DAYS:
            nap_start = datetime.combine(day, time(19, 0), tzinfo=timezone.utc)
            sleep.append({
                "id": fake_id(9, d),
                "cycle_id": 1000 + d,
                "start": stamp(nap_start),
                "end": stamp(nap_start + timedelta(minutes=40)),
                "nap": True,
                "score_state": "SCORED",
                "score": {
                    "stage_summary": {
                        "total_light_sleep_time_milli": 25 * 60_000,
                        "total_slow_wave_sleep_time_milli": 5 * 60_000,
                        "total_rem_sleep_time_milli": 5 * 60_000,
                    },
                    "sleep_performance_percentage": 9,
                },
            })

        score = 64 + 0.2 * d - 1.8 * (before - 12) + 1.5 * wobble(d, 3, 9) - (7 if busy else 0)
        score = min(98, max(5, round(score)))
        unscored = d == UNSCORED_RECOVERY_DAY
        recovery.append({
            "cycle_id": 1000 + d,
            "sleep_id": fake_id(8, d),
            "created_at": stamp(sleep_end + timedelta(minutes=15)),
            "score_state": "UNSCORABLE" if unscored else "SCORED",
            "score": None if unscored else {
                "recovery_score": score,
                "hrv_rmssd_milli": round(46 + 0.06 * d + 0.35 * (score - 60), 1),
                "resting_heart_rate": round(57 - 0.03 * d + 0.6 * wobble(d, 2, 5) - 0.05 * (score - 60)),
            },
        })

        if day.weekday() in WEEKLY_WORKOUT and not (busy and day.weekday() == 4):
            sport, below = WEEKLY_WORKOUT[day.weekday()]
            begin = datetime.combine(day, time(17, 30), tzinfo=timezone.utc)
            workouts.append({
                "id": fake_id(7, d),
                "start": stamp(begin),
                "end": stamp(begin + timedelta(minutes=50)),
                "sport_name": sport,
                "score_state": "SCORED",
                "score": {"strain": round(strain - below, 1)},
            })
    return {"cycles": cycles, "sleep": sleep, "recovery": recovery, "workouts": workouts}


def in_window(records: list[dict], start: datetime, end: datetime) -> list[dict]:
    """The records a collection call for [start, end] would return, newest first."""
    kept = [r for r in records
            if stamp(start) <= (r.get("start") or r.get("created_at")) <= stamp(end)]
    return sorted(kept, key=lambda r: r.get("start") or r.get("created_at"), reverse=True)


def window(records: dict[str, list[dict]], start: datetime, end: datetime) -> dict[str, list[dict]]:
    return {kind: in_window(items, start, end) for kind, items in records.items()}


# --- Markdown ---------------------------------------------------------------------------


def cell(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).replace("|", "\\|")


def table(headers: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    return "\n".join(lines)


def code(name: str) -> str:
    return f"`{name}`"


def stats_table(section: dict) -> str | None:
    rows = [[code(name)] + [value.get(k) for k in ("avg", "min", "max", "days_with_data", "change")]
            for name, value in section.items() if isinstance(value, dict) and "avg" in value]
    if not rows:
        return None
    return table(["field", "avg", "min", "max", "days_with_data", "change"], rows)


def trends_section(title: str, section: dict) -> list[str]:
    parts = [f"### {title}"]
    stats = stats_table(section)
    if stats:
        parts.append(stats)
    nulls = [code(k) for k, v in section.items() if v is None]
    if nulls:
        parts.append(f"No data in the window for {', '.join(nulls)}, so each is `null`.")
    scalars = [[code(k), v] for k, v in section.items() if not isinstance(v, (dict, type(None)))]
    if scalars:
        parts.append(table(["field", "value"], scalars))
    for name, value in section.items():
        if isinstance(value, dict) and "avg" not in value:
            parts.append(f"{code(name)}:\n\n" + table(["key", "value"], [[k, v] for k, v in value.items()]))
    return parts


def render() -> str:
    records = made_up_records()

    mondays = week_starts(8, NOW.date())
    first = datetime.combine(mondays[0], time.min, tzinfo=timezone.utc)
    weekly = build_weekly_summary(**window(records, first, NOW), starts=mondays)

    w30 = window(records, NOW - timedelta(days=30), NOW)
    trends = build_trends(30, w30["recovery"], w30["sleep"], w30["cycles"], w30["workouts"])

    w60 = window(records, NOW - timedelta(days=60), NOW)
    split = build_strain_vs_next_night(60, w60["cycles"], w60["sleep"], w60["recovery"])

    off = FIRST_DAY + timedelta(days=OFF_DAY)
    busy_from = FIRST_DAY + timedelta(days=BUSY_DAYS[0])
    busy_to = FIRST_DAY + timedelta(days=BUSY_DAYS[-1])
    out = [
        "<!-- Generated by scripts/gen_example_output.py. Don't edit by hand: run "
        "`python scripts/gen_example_output.py` instead. -->",
        "",
        "# Example output",
        "",
        "**Sample data from a made-up account, not a real person.**",
        "",
        "Every number on this page comes from invented records: nine weeks of days, from "
        f"Monday {FIRST_DAY:%B} {FIRST_DAY.day} to Sunday {NOW:%B} {NOW.day}, {NOW.year}, built by "
        "formulas in [`scripts/gen_example_output.py`]"
        "(https://github.com/workblock100/whoop-mcp/blob/main/scripts/gen_example_output.py). "
        "The script passes them to the same functions the tools call (`build_weekly_summary`, "
        "`build_trends` and `build_strain_vs_next_night` in `whoop_mcp/summary.py`) over each "
        f"tool's default window, ending at {NOW:%H:%M} UTC on {NOW:%B} {NOW.day}, {NOW.year}. "
        "No WHOOP account or API call is involved.",
        "",
        "The tools return JSON. The tables below show the same fields and values, with `null` "
        "where the JSON has `null`. Your MCP client reads that JSON and answers in its own "
        "words. CI regenerates this page on every pull request and fails if the committed copy "
        "is out of date, so the tables follow the code.",
        "",
        "## get_weekly_summary(weeks=8)",
        "",
        "One row per ISO week, oldest first. The made-up account has no records at all on "
        f"{off:%A}, {off:%B} {off.day} (as if the strap was off), and two busier weeks from "
        f"{busy_from:%B} {busy_from.day} to {busy_to:%B} {busy_to.day} with a little less sleep "
        "and no Friday ride.",
        "",
        table([code(k) for k in weekly["rows"][0]], [list(r.values()) for r in weekly["rows"]]),
        "",
        f"`weeks`: {weekly['weeks']}",
        "",
        f"`how_to_read`: {weekly['how_to_read']}",
        "",
        "## get_trends(days=30)",
        "",
        "Averages, ranges and direction over the last 30 days. `change` is the newer half's "
        "average minus the older half's.",
        "",
        f"`window_days`: {trends['window_days']}",
        "",
    ]
    for key, title in (("recovery", "Recovery"), ("sleep", "Sleep"),
                       ("cycles", "Day strain"), ("workouts", "Workouts")):
        for part in trends_section(f"{title} (`{key}`)", trends[key]):
            out += [part, ""]
    out += [f"`how_to_read`: {trends['how_to_read']}", ""]

    groups = ("high_strain", "lower_strain", "difference_high_minus_lower")
    fields = list(split["high_strain"])
    for name in split["difference_high_minus_lower"] or {}:
        if name not in fields:
            fields.append(name)
    out += [
        "## get_strain_vs_next_night(days=60)",
        "",
        "Each day's strain next to the following night's sleep and the next morning's recovery, "
        "split into high-strain days and the rest. The made-up numbers were written so that hard "
        "days are followed by lower recovery; that pattern is invented, not a finding.",
        "",
        table(["field", "value"], [[code(k), split[k]] for k in
                                   ("window_days", "paired_days", "high_strain_cutoff", "message")]),
        "",
        f"`split_rule`: {split['split_rule']}",
        "",
        table(["field"] + [code(g) for g in groups],
              [[code(f)] + [(split[g] or {}).get(f, "") for g in groups] for f in fields]),
        "",
        "A blank cell means the field isn't in that group's JSON: the difference has no day count.",
        "",
        f"`how_to_read`: {split['how_to_read']}",
        "",
    ]
    return "\n".join(out).rstrip("\n") + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="don't write; exit 1 if docs/example-output.md is out of date")
    args = parser.parse_args()
    page = render()
    rel = PAGE.relative_to(ROOT).as_posix()
    if args.check:
        current = PAGE.read_text(encoding="utf-8") if PAGE.exists() else ""
        if current == page:
            print(f"{rel} is up to date.")
            return 0
        sys.stdout.writelines(difflib.unified_diff(
            current.splitlines(keepends=True), page.splitlines(keepends=True),
            fromfile=f"{rel} (committed)", tofile=f"{rel} (generated)"))
        print(f"\n{rel} is out of date. Run: python scripts/gen_example_output.py", file=sys.stderr)
        return 1
    PAGE.write_text(page, encoding="utf-8", newline="\n")
    print(f"Wrote {rel}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
