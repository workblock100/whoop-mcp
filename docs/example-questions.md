# Example questions

Questions you can ask once WHOOP MCP is connected, grouped by theme. The right column shows the tool that usually answers each one. Your client picks the tools itself, so it may call a different one or several in a row.

Answers come from your own WHOOP data. This page shows no sample output; [Example output](example-output.md) shows what three of the summary tools return for a made-up account.

## Today

| Question | Tool |
|---|---|
| "How am I doing today?" | `get_today` |
| "What's my strain so far today, and what was this morning's recovery?" | `get_today` |
| "How long did I sleep last night, and what was my sleep performance?" | `get_today` |

## Recovery and HRV

| Question | Tool |
|---|---|
| "Show my recovery score, HRV and resting heart rate for each day this week." | `get_recent_recovery` |
| "Have my SpO2 or skin temperature readings changed over the last few days?" | `get_recent_recovery` |
| "What was my recovery on my highest-strain day this week?" | `get_recent_cycles`, then `get_recovery_for_cycle` |
| "How many green, yellow and red recovery days did I have in the last 30 days?" | `get_trends` |
| "Is my HRV low today compared with my normal, or is it within my usual range?" | `get_baseline_check` |

## Sleep

| Question | Tool |
|---|---|
| "Break down last night's sleep: light, deep, REM and awake time." | `get_recent_sleep`, then `get_sleep` for full detail |
| "How much deep and REM sleep am I getting? Show each night of the last two weeks and the average." | `get_sleep_stages` |
| "Did I take any naps this week?" | `get_recent_sleep` |
| "What was my average time asleep and sleep efficiency over the last 30 days?" | `get_trends` |
| "Am I building up sleep debt? How much sleep did I need each night this week, and how much did I get?" | `get_sleep_debt` |
| "How consistent are my bedtime and wake-up time over the last two weeks?" | `get_sleep_timing` |

## Strain and workouts

| Question | Tool |
|---|---|
| "List my workouts from the last two weeks with sport, strain and average heart rate." | `get_recent_workouts` |
| "How much time did I spend in each heart rate zone on my last workout?" | `get_recent_workouts`, then `get_workout` |
| "What did my training look like over the last 30 days: time, strain and heart rate zones by sport?" | `get_workout_breakdown` |
| "What was my day strain each day this week?" | `get_recent_cycles` |
| "What max heart rate, height and weight does WHOOP have for me?" | `get_body_measurements` |

## Trends over weeks

| Question | Tool |
|---|---|
| "How has my HRV moved over the last 60 days, and is my resting heart rate trending down?" | `get_trends` |
| "Is my sleep consistency getting better or worse this month?" | `get_trends` |
| "Which sports did I log most over the last 90 days, and what was my average workout strain?" | `get_trends` |
| "Compare my sleep on nights after a high-strain day with the rest of the month." | `get_recent_cycles` and `get_recent_sleep` |

## Setup check

| Question | Tool |
|---|---|
| "Which WHOOP account are you connected to?" | `get_profile` |

## Good to know

- `get_trends` covers 1 to 90 days back from now. It counts back from today, not by calendar month.
- `get_baseline_check` compares the latest recovery with your own earlier days only. It does not diagnose anything.
- `get_sleep_timing` reports local clock times, using the time zone WHOOP recorded with each sleep.
- List tools return up to 25 records per page. For longer windows the client passes `next_token` to get older pages.
- `get_cycle`, `get_sleep` and `get_workout` fetch one record by id, usually as a follow-up to a list.
- All times are in UTC, except the local clock times and dates that `get_sleep_timing`, `get_sleep_debt` and `get_sleep_stages` report.
- This server returns your data. It does not diagnose or give medical advice.
