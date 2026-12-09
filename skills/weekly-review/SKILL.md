---
name: weekly-review
description: Write a weekly review of the user's own WHOOP data (recovery, HRV, resting heart rate, sleep, strain and workouts) from the read-only tools of the whoop MCP server. Use when the user asks for a weekly WHOOP review, report or summary, or how their week went on WHOOP.
---

# Weekly WHOOP review

Write a review of the user's last week from their own WHOOP data, using only the tools of the
MCP server named `whoop` that this plugin starts. Every tool is read-only. Do not run shell
commands, read files or edit files for this review.

## Get the data

Call these three tools once each:

1. `get_weekly_summary` with `weeks` set to 4: one row per ISO week (Monday start, UTC), oldest
   first. The newest row is the current week so far.
2. `get_sleep_debt` with `nights` set to 7: hours asleep against WHOOP's sleep need, night by
   night.
3. `get_baseline_check` with `baseline_days` set to 30: the latest recovery against the user's
   own usual range.

If the newest weekly row has fewer than 4 days with data, review the row before it as "this week"
and say so in one line.

## Write the review

Start with a heading that names the week, then these sections:

1. **This week**: recovery, HRV, resting heart rate, hours asleep, sleep performance, day strain
   and workouts, each compared with the average of the earlier weeks.
2. **Sleep**: hours asleep against the sleep need without debt, the nights that met WHOOP's full
   sleep need, and the total hours short.
3. **Latest morning**: each metric from `get_baseline_check` with its status: above, below or
   within the usual range, or not enough history.
4. **Weeks**: a table with one row per week.

## Rules

- Use only numbers the tools return. Never estimate, invent or fill in a missing value; say that
  it is missing.
- Describe changes plainly, as numbers and directions: higher, lower or about the same as the
  earlier weeks. Do not diagnose, give medical advice or say what a change means for the user's
  health. The baseline check compares the user with their own history; it is not a medical alert.
- If a tool fails, name it and quote its error message in place of that section. If the message
  says the server is not signed in, tell the user to run
  `uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp auth` in a terminal.
- WHOOP data is personal health data. Keep the review in the chat; do not write it to a file
  unless the user asks.
