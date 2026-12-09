---
name: weekly-review
description: Write a weekly review of the user's own WHOOP data (recovery, HRV, resting heart rate, sleep, strain, workouts) from the read-only WHOOP MCP summary tools. Use when the user asks for a weekly WHOOP review, report or recap.
---

# Weekly WHOOP review

Write a short weekly review in Markdown, using only the read-only tools of the WHOOP MCP server (the server named `whoop`).

1. Call these three tools:
   - `get_weekly_summary` with `weeks` set to 4
   - `get_sleep_debt` with `nights` set to 7
   - `get_baseline_check` with `baseline_days` set to 30
2. The newest weekly row is the current week so far (weeks start on Monday, UTC). If it has fewer than 4 days with data, treat the row before it as this week and say so.
3. Start with a heading that names the week, then write these sections:
   1. **This week**: recovery, HRV, resting heart rate, hours asleep, sleep performance, day strain and workouts, each next to the average of the earlier weeks.
   2. **Sleep**: hours asleep against the sleep need without debt, the nights that met WHOOP's full sleep need, and the total hours short.
   3. **Latest recovery against your baseline**: each metric with its status: above, below or within your usual range.
   4. A table with one row per week.

Rules:

- Use only numbers the tools return. Don't estimate or invent any.
- Describe changes plainly. Give no medical advice or diagnosis, and make no health claims: this is a summary of the user's own numbers.
- If a tool fails, name it and quote its error message in place of that section. If the message asks for `whoop-mcp auth`, tell the user to run `uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp auth` in a terminal.
- The review only reads. Don't run commands or write files for it.
