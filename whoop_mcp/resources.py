"""MCP resources: reference text that MCP clients can read alongside the tools.

register_resources is called wherever register_tools is: the local stdio server (cli.py), demo
mode (demo.py) and hosted mode (hosted.py). GLOSSARY is where the glossary text lives;
docs/glossary.md is a copy of it for the documentation site, and tests/test_resources.py fails
if the two differ.
"""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP

GLOSSARY_URI = "whoop://glossary"

GLOSSARY = """\
# WHOOP metrics glossary

What the numbers from whoop-mcp mean: the WHOOP API field each one comes from, its unit, and
what it is in plain words. The definitions follow WHOOP's developer documentation for API v2
as of December 2026, and WHOOP may change them. Lines that start with "whoop-mcp:" describe
numbers this server works out itself, as its own code does.

whoop-mcp is an independent project, not affiliated with or endorsed by WHOOP, Inc. This
glossary says what each number is and how it is measured or calculated. It is not medical
advice, and it does not say what any value means for a person's health.

MCP clients can read this glossary from the server as the resource `whoop://glossary`.

Sources: each section names the pages it comes from. "API reference" means the field
descriptions in WHOOP's API v2 specification,
<https://api.prod.whoop.com/developer/doc/openapi.json>, whose fields the API reference at
<https://developer.whoop.com/api/> shows in its response samples.

## Records, score states and times

Sources: API reference; whoop-mcp's code.

- `score_state` is on every recovery, sleep, cycle and workout record. `SCORED` means WHOOP
  scored the record and its `score` object holds the values below. `PENDING_SCORE` means
  WHOOP is still working on it. `UNSCORABLE` means it could not be scored, commonly because
  there was not enough data for that time range. Only a `SCORED` record has a `score`.
- `start`, `end` and `created_at` are in UTC. `timezone_offset` is the user's offset from UTC
  when the record was made, written `+hh:mm`, `-hh:mm` or `Z`.
- whoop-mcp: the tools that summarize (`get_trends`, `get_weekly_summary`,
  `get_strain_vs_next_night`, `get_sleep_debt`, `get_baseline_check`, `get_sleep_timing`,
  `get_sleep_stages` and `get_workout_breakdown`)
  leave out records that are not `SCORED`, and their sleep numbers count main sleeps only,
  not naps.
- whoop-mcp: in `get_trends`, each metric has `avg`, `min` and `max` over the window,
  `days_with_data`, and `change`: the average of the newer half of the values minus the
  average of the older half, so a positive number means the metric went up. `change` is null
  with fewer than 4 values.

## Recovery

Sources: [Recovery](https://developer.whoop.com/docs/developing/user-data/recovery),
[WHOOP 101](https://developer.whoop.com/docs/whoop-101), API reference.

WHOOP describes Recovery as a daily measure of how prepared the body is to perform,
calculated when the user wakes up. WHOOP's Recovery page says it uses resting heart rate and
heart rate variability, and on WHOOP 4.0 also blood oxygen and skin temperature. Each recovery
record names the cycle it belongs to (`cycle_id`) and the sleep it goes with (`sleep_id`).

Tools: `get_recent_recovery`, `get_recovery_for_cycle` and `get_today` (`latest_recovery`)
return these fields; `get_trends`, `get_weekly_summary` and `get_baseline_check` summarize
them.

| Metric | API field (in `score`) | Unit | What it is |
|---|---|---|---|
| Recovery score | `recovery_score` | percent, 0 to 100 | How well prepared the body is to take on strain. WHOOP calls it a measure of the body's "return to baseline" after a stressor. |
| Heart rate variability (HRV) | `hrv_rmssd_milli` | milliseconds | Heart rate variability, measured as RMSSD (root mean square of successive differences). |
| Resting heart rate | `resting_heart_rate` | beats per minute | The user's resting heart rate. WHOOP's description names no unit; its other heart rate fields are in beats per minute. |
| Blood oxygen (SpO2) | `spo2_percentage` | percent | The percentage of oxygen in the user's blood. Only present for users on WHOOP 4.0 or later. |
| Skin temperature | `skin_temp_celsius` | degrees Celsius | The user's skin temperature. Only present for users on WHOOP 4.0 or later. |
| Calibrating | `user_calibrating` | true or false | True while WHOOP does not yet have enough data to give an accurate recovery. |

- WHOOP 101 names three recovery bands: green (67 to 100%), yellow (34 to 66%) and red (0 to
  33%).
- whoop-mcp: `get_trends` counts `green_days` (a score of 67 or more), `yellow_days` (34 to
  under 67) and `red_days` (under 34).
- whoop-mcp: `get_baseline_check` compares the newest scored recovery's five numbers with the
  user's own earlier days: the baseline average, its standard deviation, and a usual range of
  the average plus or minus 1.5 standard deviations (with a small minimum spread per metric).

## Sleep

Sources: [Sleep](https://developer.whoop.com/docs/developing/user-data/sleep),
[WHOOP 101](https://developer.whoop.com/docs/whoop-101), API reference.

The sleep that starts a cycle is the main sleep. The user can also take naps during the
cycle; WHOOP sets `nap` to true on a sleep that is a nap.

Tools: `get_recent_sleep`, `get_sleep` and `get_today` (`last_sleep`) return these fields;
`get_trends`, `get_weekly_summary`, `get_sleep_debt`, `get_sleep_timing`, `get_sleep_stages` and
`get_strain_vs_next_night` summarize them.

Sleep stages are in `score.stage_summary`. WHOOP's stages are light, REM and slow wave sleep,
which WHOOP also calls deep sleep. Times are in milliseconds (one hour is 3,600,000 ms).

| API field (in `score.stage_summary`) | Unit | What it is |
|---|---|---|
| `total_in_bed_time_milli` | milliseconds | Total time the user spent in bed. |
| `total_awake_time_milli` | milliseconds | Time awake. |
| `total_light_sleep_time_milli` | milliseconds | Time in light sleep. |
| `total_slow_wave_sleep_time_milli` | milliseconds | Time in slow wave sleep (SWS), or deep sleep. |
| `total_rem_sleep_time_milli` | milliseconds | Time in REM (rapid eye movement) sleep. |
| `total_no_data_time_milli` | milliseconds | Time during the sleep when WHOOP received no data from the user. |
| `sleep_cycle_count` | a count | Number of sleep cycles during the sleep. |
| `disturbance_count` | a count | Number of times the user was disturbed during the sleep. |

- whoop-mcp: `hours_asleep` is light plus slow wave (deep) plus REM sleep, in hours. Time
  awake in bed is not counted.
- whoop-mcp: `get_sleep_stages` gives each stage in minutes and as a share of time in bed, per
  night and on average, for main sleeps only.

| Metric | API field (in `score`) | Unit | What it is |
|---|---|---|---|
| Sleep performance | `sleep_performance_percentage` | percent, 0 to 100 | Time asleep as a percentage of the sleep the user needed. Missing until WHOOP has enough data to calculate the user's sleep need. |
| Sleep efficiency | `sleep_efficiency_percentage` | percent, 0 to 100 | The percentage of time in bed that the user was actually asleep. |
| Sleep consistency | `sleep_consistency_percentage` | percent, 0 to 100 | How similar this sleep's start and wake times are to the previous day's. Missing until WHOOP has enough sleep data. |
| Respiratory rate | `respiratory_rate` | breaths per minute | The user's respiratory rate during the sleep. WHOOP's description names no unit; whoop-mcp's output schema labels it breaths per minute. |

- whoop-mcp: `get_sleep_timing` turns each main sleep's `start` and `end` into local clock
  times with the record's `timezone_offset`.

## Sleep need and sleep debt

Sources: [Sleep](https://developer.whoop.com/docs/developing/user-data/sleep),
[WHOOP 101](https://developer.whoop.com/docs/whoop-101), API reference.

`score.sleep_needed` breaks down how much sleep the user needed before this sleep. Its parts
are in milliseconds, and adding them up gives the whole need. WHOOP 101 says WHOOP works out
sleep need from sleep debt and the previous day's activity, and WHOOP's Sleep page says naps
reduce the sleep needed for the next cycle.

| API field (in `score.sleep_needed`) | Unit | What it is |
|---|---|---|
| `baseline_milli` | milliseconds | The sleep the user needs, based on their historical trends. |
| `need_from_sleep_debt_milli` | milliseconds | Sleep debt: the difference between the sleep the user's body required and the sleep they actually got. |
| `need_from_recent_strain_milli` | milliseconds | Extra sleep need from the user's recent strain. |
| `need_from_recent_nap_milli` | milliseconds | Less sleep need because of recent naps: zero or a negative number. |

whoop-mcp: `get_sleep_debt` gives each night two needs, in hours.

- `hours_needed_whoop` is WHOOP's whole need: all four parts added up.
- `hours_needed_without_debt` is the same need without the sleep-debt part.
- `hours_short_of_whoop_need` and `hours_short_without_debt` are each need minus hours asleep.
  A positive number means less sleep than the need.
- `total_hours_short` adds up `hours_short_without_debt` over the nights. WHOOP's sleep-debt
  part already carries shortfalls from earlier nights, so leaving it out counts each missed
  hour once.

## Cycles and strain

Sources: [Cycle](https://developer.whoop.com/docs/developing/user-data/cycle),
[WHOOP 101](https://developer.whoop.com/docs/whoop-101), API reference.

WHOOP measures in physiological cycles instead of calendar days, because sleeping and waking
don't line up with midnight. A cycle starts with a sleep. The current cycle has a `start` and
no `end` yet.

Tools: `get_recent_cycles`, `get_cycle` and `get_today` (`current_cycle`) return these fields;
`get_trends` (`day_strain`, `kilojoule`), `get_weekly_summary` (`avg_day_strain`,
`total_day_strain`) and `get_strain_vs_next_night` summarize them.

| Metric | API field | Unit | What it is |
|---|---|---|---|
| Day strain | `score.strain` | 0 to 21 | WHOOP's measure of cardiovascular load: the strain on the user's cardiovascular system during the cycle, based on their heart rate. |
| Energy | `score.kilojoule` | kilojoules | Energy the user expended during the cycle. |
| Average heart rate | `score.average_heart_rate` | beats per minute | The user's average heart rate during the cycle. |
| Max heart rate | `score.max_heart_rate` | beats per minute | The user's highest heart rate during the cycle. |
| Steps | `step_count` | steps | Total steps taken during the cycle, so far for the current cycle. Null when there is no step data, for example when the device was not worn for the whole cycle. |

- WHOOP 101: the strain score is on a 0 to 21 scale based on the Borg Scale of Perceived
  Exertion, and the scale is not linear. WHOOP names four bands: light (0 to 9), moderate (10
  to 13), high (14 to 17) and all out (18 to 21).

## Workouts and heart rate zones

Sources: [Workout](https://developer.whoop.com/docs/developing/user-data/workout),
[User](https://developer.whoop.com/docs/developing/user-data/user), API reference.

Tools: `get_recent_workouts` and `get_workout` return these fields; `get_trends` (`count`,
`strain`, `by_sport`), `get_weekly_summary` (`workout_count`) and `get_workout_breakdown`
summarize them.

| Metric | API field | Unit | What it is |
|---|---|---|---|
| Sport | `sport_name` | text | Name of the WHOOP sport performed. |
| Workout strain | `score.strain` | 0 to 21 | The strain the workout put on the user's cardiovascular system, based on their heart rate. Same scale as day strain. |
| Energy | `score.kilojoule` | kilojoules | Energy the user expended during the workout. |
| Average heart rate | `score.average_heart_rate` | beats per minute | The user's average heart rate during the workout. |
| Max heart rate | `score.max_heart_rate` | beats per minute | The user's highest heart rate during the workout. |
| Heart rate recorded | `score.percent_recorded` | percent, 0 to 100 | How much of the workout's heart rate data WHOOP received. |
| Distance | `score.distance_meter` | meters | Distance travelled. Only present if distance data was sent to WHOOP. |
| Altitude gain | `score.altitude_gain_meter` | meters | Altitude climbed; going down is not subtracted. Only present with altitude data. |
| Altitude change | `score.altitude_change_meter` | meters | Altitude difference between the start and the end. Only present with altitude data. |

Heart rate zones are in `score.zone_durations`: the time spent in each of six zones, in
milliseconds. WHOOP's API reference names each zone's level of effort, but not the heart rate
range that defines it.

| API field (in `score.zone_durations`) | Zone |
|---|---|
| `zone_zero_milli` | Zone 0: very light activity |
| `zone_one_milli` | Zone 1: light activity |
| `zone_two_milli` | Zone 2: moderate activity |
| `zone_three_milli` | Zone 3: hard activity |
| `zone_four_milli` | Zone 4: very hard activity |
| `zone_five_milli` | Zone 5: maximum effort |

`get_body_measurements` returns `height_meter` (meters), `weight_kilogram` (kilograms) and
`max_heart_rate`: the max heart rate WHOOP calculated for the user.
"""


def register_resources(mcp: FastMCP) -> None:
    """Attach the reference resources to the given FastMCP server."""

    @mcp.resource(
        GLOSSARY_URI,
        name="glossary",
        title="WHOOP metrics glossary",
        description=(
            "What each WHOOP metric in this server's results means: its WHOOP API field, its "
            "unit and a plain-words definition. Not affiliated with WHOOP; not medical advice."
        ),
        mime_type="text/markdown",
    )
    def glossary() -> str:
        return GLOSSARY
