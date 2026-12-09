# Why the summary tools matter

This server has two kinds of tools for questions about the past few weeks:

- **List tools** (`get_recent_recovery`, `get_recent_sleep`, `get_recent_cycles`, `get_recent_workouts`) return WHOOP's records as they come from the API, one page of up to 25 records per call.
- **Summary tools** page through the same records on the server and return one short result. This page measures `get_trends` (averages, ranges and direction of change) and `get_weekly_summary` (one row per week), plus `get_workout_breakdown` (totals by sport) for a question about training. The others, `get_strain_vs_next_night`, `get_sleep_debt`, `get_baseline_check`, `get_sleep_timing` and `get_sleep_stages`, page on the server in the same way.

Everything a tool returns goes into the AI client's context, where it takes up room and costs tokens. This page measures how much less the client has to read when it answers a 30-day or 90-day question with a summary tool instead of the list tools.

This project is not affiliated with WHOOP.

## The question

Take a question like "How have my recovery, sleep and strain been over the last 30 days?" With only the list tools, the client has to call each one, follow `next_token` until the window is covered, and read every record. With `get_trends` it makes one call. How many bytes (and roughly how many tokens) does each route put in front of the model?

## Method

`scripts/measure_context.py` answers that without real data and without the network:

1. It builds an invented 90-day dataset from a fixed random seed: one cycle, one main sleep and one recovery a day, naps on some days, workouts on about two days in three, and the occasional night WHOOP could not score. The records use the field names and nesting of WHOOP API v2 collection responses, with numbers given to the same decimal places as the response samples in WHOOP's API reference (developer.whoop.com/api, checked on 2026-12-08). Per record they come out about the size of those samples: roughly 320 to 890 bytes each as compact JSON.
2. For the last 30 and the last 90 days it splits each collection into pages of 25 records, newest first, the way the list tools return them, and adds up the JSON size of every page.
3. It calls the real `build_trends` and `build_weekly_summary` functions from `whoop_mcp/summary.py` on the same records and measures the JSON size of what they return. For `get_weekly_summary` it asks for every ISO week the window touches (5 weeks for 30 days, 14 for 90).
4. It estimates tokens as bytes divided by 4. That is a rough rule of thumb, not a tokenizer.

It does this for three questions that need different amounts of raw data: one that needs all four collections, one about sleep only, and one about recovery only. The summary tools return the same result for all three, because they always cover everything.

A separate line does the same for a question about training by sport: the workout pages alone against one `get_workout_breakdown` result, from the real `build_workout_breakdown`.

Sizes are compact JSON (no spaces). The last line of the output repeats the first question with JSON indented by two spaces, to show how much formatting moves the result.

## Results

This is the script's output, pasted unchanged. A CI check reruns the script on every pull request and push to `main` and fails if this block no longer matches.

<!-- measure_context:start -->

Synthetic dataset: seed 20260430, "now" is 2026-04-30T20:00:00.000Z, pages of 25 records, ~tokens = bytes / 4 (a rough estimate).

| Window | Cycles | Recoveries | Sleeps (of which naps) | Workouts | Unscored records |
|---|---:|---:|---:|---:|---:|
| 30 days | 30 | 30 | 31 (1) | 27 | 0 |
| 90 days | 90 | 90 | 95 (5) | 71 | 2 |

Average bytes per record as compact JSON (90-day window): recovery 345, sleep 880, cycles 324, workouts 679.

| Question | Window | List-tool calls (API pages) | Raw list output: bytes (~tokens) | get_trends: bytes (~tokens) | get_weekly_summary: weeks, bytes (~tokens) | Raw / get_trends | Raw / get_weekly_summary |
|---|---|---:|---:|---:|---:|---:|---:|
| Recovery, sleep, strain and workouts | 30 days | 8 (recovery 2, sleep 2, cycles 2, workouts 2) | 66,339 (~16,585) | 1,355 (~339) | 5 weeks, 1,752 (~438) | 49.0x | 37.9x |
| Recovery, sleep, strain and workouts | 90 days | 15 (recovery 4, sleep 4, cycles 4, workouts 3) | 193,025 (~48,256) | 1,358 (~340) | 14 weeks, 4,263 (~1,066) | 142.1x | 45.3x |
| Sleep only | 30 days | 2 (sleep 2) | 27,602 (~6,900) | 1,355 (~339) | 5 weeks, 1,752 (~438) | 20.4x | 15.8x |
| Sleep only | 90 days | 4 (sleep 4) | 83,906 (~20,976) | 1,358 (~340) | 14 weeks, 4,263 (~1,066) | 61.8x | 19.7x |
| Recovery only | 30 days | 2 (recovery 2) | 10,521 (~2,630) | 1,355 (~339) | 5 weeks, 1,752 (~438) | 7.8x | 6.0x |
| Recovery only | 90 days | 4 (recovery 4) | 31,334 (~7,834) | 1,358 (~340) | 14 weeks, 4,263 (~1,066) | 23.1x | 7.4x |

Workouts by sport (time, strain, kilojoules and heart rate zones), compact JSON: 30 days: 2 list-tool calls, raw 18,412 bytes (~4,603 tokens), get_workout_breakdown 2,291 bytes (~573 tokens), 8.0x; 90 days: 3 list-tool calls, raw 48,385 bytes (~12,096 tokens), get_workout_breakdown 2,324 bytes (~581 tokens), 20.8x.

Same first question with JSON indented by 2 spaces instead of compact: 30 days: raw 92,048 bytes, get_trends 2,028 bytes (45.4x); 90 days: raw 267,682 bytes, get_trends 2,031 bytes (131.8x).

<!-- measure_context:end -->

## What the numbers say

- **The summary stays the same size; the raw records grow with the window.** `get_trends` returns about 1.4 KB whether the window is 30 or 90 days. Reading the raw records for all four collections is about 66 KB for 30 days and about 193 KB for 90 days, so the gap widens from about 49 times to about 142 times.
- **`get_weekly_summary` grows by one row per week**, about 280 bytes each, so it is bigger than `get_trends` but still a small fraction of the raw records.
- **The saving is smallest when the question needs only one small collection.** Recovery records are the smallest (about 345 bytes each), so for "how was my recovery over the last 30 days?" the raw route is about 10.5 KB against about 1.4 KB: roughly 8 times less, or about 2,300 tokens saved by the rough estimate. That is a real but modest saving. For shorter windows it shrinks further: a week of recovery records is about 7 × 345 ≈ 2.4 KB, not much more than the 1.4 KB `get_trends` returns.
- **The list tools also take more calls.** The four-collection question needs 8 list-tool calls for 30 days and 15 for 90, each waiting on the model to pass `next_token` back. The summary tools need one.

## Limits of the estimate

- **The data is invented.** Real accounts have different numbers of naps, workouts and unscored days, and so different record counts. The sizes per record match WHOOP's published samples closely, so totals should scale in about the same way, but your own numbers will differ.
- **Bytes divided by 4 is only a rough token count.** Real tokenizers differ, and JSON full of ids, timestamps and long decimals often takes more tokens per byte than English text. Treat the token columns as an order of magnitude. Both sides are JSON, so the ratios between columns are more dependable than the absolute counts, though not exact either: the summaries include a sentence of plain English (`how_to_read`), which tokenizes differently from ids and numbers.
- **What the client actually receives depends on the client and the MCP SDK.** The text may be indented, and a result may also travel as structured content next to the text. Indenting adds about 40 to 50 percent to both sides here and leaves the ratio a little lower (see the last line of the output). Whether a client shows the model one copy or both is up to the client.
- **Per-call overhead is not counted.** Each list-tool call also costs the request, the model's own turn and any text around it, so the raw route's real cost is somewhat higher than shown.
- **A client might not page through everything.** It could stop after the first page and answer from part of the window. That reads less, but the answer then covers fewer days than asked.
- **The summaries answer trend questions, not every question.** `get_trends` and `get_weekly_summary` drop daily values and details such as SpO2, skin temperature, sleep stages per night and individual workouts. `get_sleep_stages` gives sleep stages night by night, but `get_workout_breakdown` adds up heart rate zones by sport, not per workout. "Which day was my worst recovery?" or "show me last Tuesday's workout" still needs the list or detail tools.
- **The server still makes the same WHOOP API requests.** `get_trends` and `get_weekly_summary` page through the API on the server, and they fetch all four collections even for a sleep-only question. They save context in the client, not API calls.

## Rerun it

You need Python 3.11 or newer and a clone of this repository. The script uses only the standard library and the repository's own `whoop_mcp/summary.py`; it needs no WHOOP account, no tokens and no network.

```bash
python scripts/measure_context.py                               # print the report
python scripts/measure_context.py --check docs/why-summaries.md # compare with this page
python scripts/measure_context.py --write docs/why-summaries.md # update this page
```

If you change `whoop_mcp/summary.py` or the script and the output changes, run the `--write` command and update the numbers in "What the numbers say" to match. CI (`.github/workflows/measure-context.yml`) runs the `--check` command and fails until the block above matches.
