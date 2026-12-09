# Prompt cookbook

Twenty questions a WHOOP wearer might ask Codex, Claude or another MCP client, with the tool calls that answer each one, the fields that come back, and one tip per question. Use it to see what this server can do, or to check an answer when your client picks an odd tool. For a shorter list of questions by theme, see [Example questions](example-questions.md).

This is an independent project, not affiliated with WHOOP, Inc. The server returns your own numbers. It doesn't interpret them, and nothing here is health or medical advice.

## How to read a recipe

- **Calls** are the tool calls a client should make, written as `tool(argument=value)`. In MCP terms, `get_recent_sleep(days=2, limit=5)` is the tool `get_recent_sleep` with the arguments `{"days": 2, "limit": 5}`. Your client chooses its own calls, so it may do something slightly different.
- **Returns** names the fields that answer the question. A path like `score.recovery_score` is a field inside each WHOOP record.
- **Tip** is one way to get a better answer, often a follow-up question.

A few things hold for every recipe:

- All times in WHOOP's records are UTC. Each sleep, workout and cycle record has a `timezone_offset` (for example `-05:00`) that a client can use to show local times.
- `days` counts back from now in 24-hour steps. "This week" with `days=7` means the last seven days, not Monday to Sunday. `get_weekly_summary` is the tool that uses calendar weeks.
- The list tools (`get_recent_recovery`, `get_recent_sleep`, `get_recent_workouts`, `get_recent_cycles`) return one page, `{"records": [...], "next_token": ...}`, newest first. A page holds at most 25 records (`limit` is clamped to 1 to 25). When `next_token` isn't null, the client calls again with it to get older records.
- A record WHOOP hasn't scored yet has `score_state` `PENDING_SCORE` (or `UNSCORABLE`) and no `score`. The summary tools skip these. With the list tools, ask the client to skip them too.
- Units: fields ending in `_milli` are milliseconds, so `hrv_rmssd_milli` is HRV in ms. Heart rates are beats per minute, `kilojoule` is energy in kJ, and strain is WHOOP's 0 to 21 scale.

Contents:

- [Today and last night](#today-and-last-night)
- [Recovery and HRV](#recovery-and-hrv)
- [Sleep](#sleep)
- [Strain and training](#strain-and-training)
- [Trends over weeks and months](#trends-over-weeks-and-months)
- [Comparing periods](#comparing-periods)
- [What it can't answer](#what-it-cant-answer)

Recipes 13 and 14 combine two tools.

## Today and last night

### 1. How am I doing today?

> "How am I doing today?"

**Calls**

```text
get_today()
```

**Returns** three records from the last two days:

- `current_cycle`: the newest cycle. `score.strain` is your strain so far, and a cycle still in progress has no `end`.
- `latest_recovery`: `score.recovery_score` (0 to 100), `score.hrv_rmssd_milli` and `score.resting_heart_rate`.
- `last_sleep`: the newest sleep, with `score.sleep_performance_percentage` and `score.stage_summary`.

Any of the three is `null` when there was no record. If a lookup fails, the answer has a key such as `latest_recovery_error` in its place.

**Tip:** `last_sleep` is the newest sleep of any kind, so after an afternoon nap it is the nap (`nap: true`). Add "if that was a nap, show me last night instead", and the client can follow up as in recipe 2.

### 2. How long did I actually sleep last night?

> "How long did I actually sleep last night, and how long was I in bed?"

**Calls**

```text
get_recent_sleep(days=2, limit=5)
```

**Returns** sleep records, newest first. The client takes the newest one with `nap: false` and reads its `score.stage_summary`:

- `total_in_bed_time_milli` and `total_awake_time_milli`
- `total_light_sleep_time_milli`, `total_slow_wave_sleep_time_milli` and `total_rem_sleep_time_milli`

Time asleep is light plus slow wave plus REM, which is how `get_trends` counts `hours_asleep`. `score.sleep_efficiency_percentage` is WHOOP's own efficiency figure for the night.

**Tip:** Ask for "hours and minutes". Otherwise a client may hand back raw milliseconds or decimal hours.

### 3. When did I go to sleep and wake up?

> "What time did I go to sleep and wake up last night, in my local time?"

**Calls**

```text
get_recent_sleep(days=2, limit=5)
```

**Returns** `start` and `end` of the newest sleep with `nap: false`, in UTC, and `timezone_offset`, the offset where you were when it was recorded. `start` and `end` bound the whole sleep, including time awake in bed.

**Tip:** Keep "in my local time" in the question. The client then applies `timezone_offset` to `start` and `end`; without it you may get UTC times that are hours off.

## Recovery and HRV

### 4. My recovery, HRV and resting heart rate each day

> "Show my recovery score, HRV and resting heart rate for each day this week."

**Calls**

```text
get_recent_recovery(days=7)
```

**Returns** recovery records, newest first (WHOOP sorts them by the start of the sleep each one belongs to). Each has `created_at`, `cycle_id`, `sleep_id`, `score_state` and a `score` with `recovery_score`, `hrv_rmssd_milli` and `resting_heart_rate`.

**Tip:** Ask for "a table, one row per day, oldest at the top, leaving out mornings that aren't scored yet", so a pending morning doesn't show up as a zero.

### 5. Is this morning's HRV in my usual range?

> "Is this morning's HRV inside my usual range for the last month?"

**Calls**

```text
get_baseline_check(baseline_days=30)
```

**Returns** `latest`, the newest scored recovery (usually this morning's), and under `metrics.hrv_rmssd_milli` its `latest` value, `baseline_avg` and `baseline_sd` over the 30 days before it, `usual_range` (the average plus or minus 1.5 times `sd_used`), `sd_from_baseline` and `status`: `within_usual_range`, `above_usual_range`, `below_usual_range`, `not_enough_history` (fewer than 7 baseline days) or `no_latest_value`. Recovery score, resting heart rate, SpO2 and skin temperature get the same fields, and `outside_usual_range` lists the metrics outside their range.

**Tip:** Ask for the gap in milliseconds and as a percentage of your 30-day average. That keeps the answer about your own data instead of general HRV figures from elsewhere.

### 6. How many green, yellow and red days did I have?

> "How many green, yellow and red recovery days did I have in the last 30 days?"

**Calls**

```text
get_trends(days=30)
```

**Returns** `recovery.green_days` (recovery score 67 or more), `recovery.yellow_days` (34 to 66) and `recovery.red_days` (below 34), plus `recovery.recovery_score` with its `avg`, `min`, `max` and `change`. Only scored recoveries count.

**Tip:** Follow up with "and over the last 90 days?" (`days=90`, the most `get_trends` accepts) to see whether the last month was typical for you.

### 7. Have my blood oxygen and skin temperature changed?

> "Have my blood oxygen and skin temperature readings changed over the last two weeks?"

**Calls**

```text
get_recent_recovery(days=14)
```

**Returns** per record `score.spo2_percentage`, `score.skin_temp_celsius` and `created_at` for the date, plus `score.user_calibrating`, which is `true` while WHOOP is still calibrating to you. WHOOP's recovery docs name these two readings for WHOOP 4.0 members, so they can be missing on older straps.

**Tip:** Ask the client to show a missing reading as "no reading", not as 0, so a night without data doesn't look like a sudden drop.

## Sleep

### 8. Break down last night's sleep stages

> "Break down last night's sleep: light, deep, REM and awake time, and how many disturbances there were."

**Calls**

```text
get_sleep_stages(nights=1)
```

**Returns** one row in `nights` for the newest scored main sleep (naps are left out), with `woke_on`, the local date it ended:

- `in_bed_minutes`, and `light_minutes`, `deep_minutes` (WHOOP's slow wave sleep), `rem_minutes` and `awake_minutes`
- `light_pct`, `deep_pct`, `rem_pct` and `awake_pct`, each stage's share of time in bed
- `sleep_cycles`, `disturbances` and `sleep_efficiency_percentage`

**Tip:** Ask for `nights=14` to see last night next to your two-week `average`. For time with no data or the respiratory rate, which this tool leaves out, the client can read the night's raw record from `get_recent_sleep(days=2, limit=5)`: `score.stage_summary.total_no_data_time_milli` and `score.respiratory_rate`.

### 9. How much sleep did WHOOP say I needed?

> "How much sleep did WHOOP say I needed last night, and what made up that number?"

**Calls**

```text
get_recent_sleep(days=2, limit=5)
```

**Returns**, for the newest main sleep (`nap: false`), `score.sleep_needed`:

- `baseline_milli`
- `need_from_sleep_debt_milli`
- `need_from_recent_strain_milli`
- `need_from_recent_nap_milli`, which can be negative because naps lower the need

`score.sleep_performance_percentage` is WHOOP's score for the night against that need.

**Tip:** Ask for the four parts as a small table in hours and minutes with the total at the bottom. A negative nap line is expected, not an error.

### 10. Did I nap this week?

> "Did I take any naps this week, and how long was I asleep in each one?"

**Calls**

```text
get_recent_sleep(days=7)
```

**Returns** the records with `nap: true`, each with `start`, `end` and `timezone_offset`, and, once scored, a `score.stage_summary` with the light, slow wave and REM totals. A week of nights and naps usually fits on one page; if `next_token` isn't null, the client fetches the next page.

**Tip:** Ask for time asleep, not just `end` minus `start`. A nap's stage totals show how much of it was actually sleep.

## Strain and training

### 11. What workouts did I do?

> "List my workouts from the last two weeks with sport, strain and average heart rate."

**Calls**

```text
get_recent_workouts(days=14)
```

**Returns** workout records, newest first: `sport_name`, `start`, `end`, and a `score` with `strain` (0 to 21), `average_heart_rate`, `max_heart_rate`, `kilojoule`, and `distance_meter`, `altitude_gain_meter` and `altitude_change_meter` where the sport records them.

**Tip:** If you think in calories, ask for energy in kcal as well. The client divides `kilojoule` by 4.184.

### 12. Time in each heart rate zone

> "How much time did I spend in each heart rate zone on my last workout?"

**Calls**

```text
get_recent_workouts(days=14, limit=5)
```

**Returns**, for the newest scored workout, `score.zone_durations` with `zone_zero_milli`, `zone_one_milli`, `zone_two_milli`, `zone_three_milli`, `zone_four_milli` and `zone_five_milli`, plus `score.percent_recorded`, how much of the workout had heart rate data. Asking for five records instead of one covers the case where the newest workout isn't scored yet.

**Tip:** Ask the client to mention `percent_recorded` when it is low: the zones only cover the part of the workout that had heart rate data.

### 13. My hardest day this week, and the next morning's recovery (two tools)

> "Which day this week had my highest strain, and what was my recovery the next morning?"

**Calls**

```text
get_recent_cycles(days=7)
get_recovery_for_cycle(cycle_id=<id of the cycle after the hardest one>)
```

**Returns** each day's cycle from `get_recent_cycles`, with `id`, `start`, `end` and a `score` with `strain`, `kilojoule`, `average_heart_rate` and `max_heart_rate`. The client picks the highest `score.strain`. A cycle begins with the main sleep, so a cycle's own recovery is the morning that started that day; the morning after a hard day belongs to the next cycle. The client passes that next cycle's `id` to `get_recovery_for_cycle`, which returns one recovery record with `score.recovery_score`, `score.hrv_rmssd_milli` and `score.resting_heart_rate`.

**Tip:** If your hardest day is today, there is no next morning yet. Ask for "my hardest completed day" to skip the cycle still in progress.

### 14. How close did I get to my max heart rate? (two tools)

> "How close did I get to my max heart rate in my workouts this month?"

**Calls**

```text
get_body_measurements()
get_recent_workouts(days=30)
```

**Returns** `max_heart_rate` from `get_body_measurements` (along with `height_meter` and `weight_kilogram`), and `score.max_heart_rate` and `sport_name` for each workout. The client shows each workout's peak as a share of the max on file. Thirty days can hold more than 25 workouts; if `next_token` is set, the client fetches the next page.

**Tip:** If a workout peak is above the max on file, ask the client to report it as it is rather than capping it at 100%.

## Trends over weeks and months

### 15. How have my HRV and resting heart rate moved?

> "How have my HRV and resting heart rate moved over the last three months?"

**Calls**

```text
get_trends(days=90)
```

**Returns** `recovery.hrv_rmssd_milli` and `recovery.resting_heart_rate`, each with `avg`, `min`, `max`, `days_with_data` and `change`. `change` is the average of the newer half of the readings minus the average of the older half, so a positive `change` means the metric went up. The answer's `how_to_read` field says the same.

**Tip:** One `change` number hides the shape. Follow up with "now show it week by week" and the client can use `get_weekly_summary`, as in recipe 16.

### 16. A week-by-week table for six months

> "Give me a week-by-week table of my recovery, sleep and strain for the last six months."

**Calls**

```text
get_weekly_summary(weeks=26)
```

**Returns** `rows`, oldest first, one per ISO week (Monday to Sunday, UTC): `week_start`, `iso_week`, `days_with_data`, `avg_recovery_score`, `avg_hrv_rmssd_milli`, `avg_resting_heart_rate`, `avg_hours_asleep`, `avg_sleep_performance_percentage`, `avg_day_strain`, `total_day_strain` and `workout_count`. The last row is the current week so far. 26 weeks is the most it takes.

**Tip:** Ask the client to mark weeks with a low `days_with_data`. A week with two days of data doesn't compare fairly with a full one.

### 17. Which sports did I log most?

> "Which sports did I log most over the last 90 days, and what was my average workout strain?"

**Calls**

```text
get_trends(days=90)
```

**Returns** `workouts.count`, `workouts.by_sport` (sport name to number of workouts, most first) and `workouts.strain` with `avg`, `min`, `max` and `change`. Whole-day strain is separate, in `cycles.day_strain`.

**Tip:** `by_sport` counts workouts but has no strain per sport. For that, follow up with "break the strain down by sport", and the client can call `get_workout_breakdown(days=90)`, which gives each sport's count, minutes, total and average strain, kilojoules and minutes in each heart rate zone.

## Comparing periods

### 18. Was this week better than last week?

> "How did this week compare with last week for recovery, sleep and strain?"

**Calls**

```text
get_weekly_summary(weeks=2)
```

**Returns** two rows, last week and this week so far, each with `avg_recovery_score`, `avg_hrv_rmssd_milli`, `avg_hours_asleep`, `avg_sleep_performance_percentage`, `avg_day_strain`, `workout_count` and `days_with_data`.

**Tip:** Early in the week the current row holds a day or two. Ask for `weeks=3` and "compare the last two complete weeks" for a like-for-like answer.

### 19. The last 30 days against the 30 before

> "How do the last 30 days compare with the 30 days before that?"

**Calls**

```text
get_trends(days=60)
```

**Returns** a `change` for every metric: recovery score, HRV and resting heart rate under `recovery`; hours asleep, sleep performance, efficiency, consistency and respiratory rate under `sleep`; `day_strain` and `kilojoule` under `cycles`; and `strain` under `workouts`. Each `change` is the newer half of the readings minus the older half. The halves are split by number of readings, not by date, so with gaps in your data they are close to, not exactly, 30 days each. `change` is `null` when a metric has fewer than 4 readings.

**Tip:** For an exact calendar split, ask for `get_weekly_summary(weeks=9)` and "average the four complete weeks before this one against the four weeks before those".

### 20. Nights after hard days compared with other nights

> "On nights after my hardest days, do I sleep less and wake up with lower recovery and HRV?"

**Calls**

```text
get_strain_vs_next_night(days=60)
```

**Returns** `paired_days`, `split_rule` and `high_strain_cutoff`, then two groups, `high_strain` and `lower_strain`, each with `days`, `avg_strain`, `next_night_hours_asleep`, `next_night_sleep_performance_percentage`, `next_morning_recovery_score` and `next_morning_hrv_rmssd_milli`. `difference_high_minus_lower` is the high group minus the lower group, so a negative number means lower after hard days. If either group has fewer than 4 days, `message` says so and the averages are left out.

**Tip:** If `message` says there isn't enough data, ask again with `days=90`, the longest window the tool takes. Either way, the result is a pattern in your own data, not proof of a cause, as the answer's `how_to_read` says.

## What it can't answer

WHOOP's v2 API returns six kinds of record: basic profile, body measurements, cycles, recovery, sleep and workouts (see WHOOP's [API reference](https://developer.whoop.com/api/)). This server reads only those, so these questions are out of reach:

- **Journal entries.** The behaviors you log in the WHOOP Journal have no API endpoint. A question such as "does a late meal change my recovery?" can't be answered from this data.
- **Stress Monitor.** There are no stress scores or stress timelines in the API.
- **Continuous heart rate.** WHOOP's [support page](https://developer.whoop.com/docs/developing/support/) says continuous heart rate data isn't available through the API. You get average and maximum heart rate and time in each zone, not a heart rate graph.
- **Workout detail beyond the summary.** A workout record has no GPS route, laps or splits, and no sets, reps or weights. Strength Trainer sessions arrive as ordinary workouts with strain and heart rate.
- **Other app features with no endpoint,** such as Healthspan, VO2 max, Sleep Planner bedtime suggestions and WHOOP Coach conversations.
- **Steps, mostly.** WHOOP's [cycle docs](https://developer.whoop.com/docs/developing/user-data/cycle/) describe an optional `step_count` on cycle records. `get_recent_cycles` and `get_cycle` pass records through unchanged, so you see it if WHOOP sends it, but `get_trends` and `get_weekly_summary` don't summarize steps.
- **Anyone else's data.** Only the member who signed in. No teams, friends or leaderboards.
- **Data from other apps,** such as Apple Health or Strava.
- **More than 90 days in one summary.** The summary tools take at most 90 days or nights, and `get_weekly_summary` at most 26 weeks. Older records are only reachable by paging a list tool with a large `days` and many `next_token` calls.
- **Medical answers.** The server returns your numbers. It doesn't diagnose or interpret them, and your client shouldn't present them as medical advice.

The WHOOP API details on this page were checked against developer.whoop.com in December 2026.
