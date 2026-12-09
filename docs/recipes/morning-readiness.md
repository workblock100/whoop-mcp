# Recipe: a morning note on a schedule

Every morning, your computer runs Codex or Claude Code with no chat window. The agent calls two read-only WHOOP MCP tools and writes a short Markdown note to a file in your home folder:

- `get_today`: the current cycle (strain so far), the latest recovery and the last sleep.
- `get_baseline_check`: the latest recovery against your own usual range over the 30 days before it.

It's the daily companion to the [weekly report](weekly-report.md): the same setup, the same reports folder and the same privacy notes. This page covers what's different. Everything runs on your own machine, where `whoop-mcp auth` saved your tokens.

This is an independent project, not affiliated with or endorsed by WHOOP, Inc. The note repeats your own numbers. It isn't health or medical advice.

The ready-made files are in [examples/morning-readiness/](../../examples/morning-readiness/):

| File | What it does |
|---|---|
| [`morning-note.sh`](../../examples/morning-readiness/morning-note.sh) | Runs `codex exec` or `claude -p` on macOS and Linux: `--agent codex` or `--agent claude` |
| [`morning-note.ps1`](../../examples/morning-readiness/morning-note.ps1) | The same on Windows: `-Agent codex` or `-Agent claude` |
| [`prompt.txt`](../../examples/morning-readiness/prompt.txt) | The prompt both send. Edit it to change the note |
| [`local.whoop-mcp.morning-note.plist`](../../examples/morning-readiness/local.whoop-mcp.morning-note.plist) | A launchd job for macOS, every day at 07:30 |

The prompt asks for a heading with the date and, in under 120 words: the recovery score, HRV and resting heart rate, each with its status against your usual range; when the last sleep started and ended, hours asleep, sleep performance and sleep efficiency; and strain so far.

## Try it without a WHOOP account

[Demo mode](../demo.md) serves made-up data for a fictional person through the same tools.

1. Add the `whoop-demo` server to your agent, as in step 1 of the weekly report's [Try it without a WHOOP account](weekly-report.md#try-it-without-a-whoop-account).
2. Run the script with `--demo` (on Windows, `-Demo`):

    ```bash
    examples/morning-readiness/morning-note.sh --agent codex --demo
    examples/morning-readiness/morning-note.sh --agent claude --demo
    ```

    ```powershell
    .\examples\morning-readiness\morning-note.ps1 -Agent codex -Demo
    ```

The note lands in `~/whoop-reports/whoop-morning-demo-YYYY-MM-DD.md` and says in its first line that the data is sample data.

## Before you start (your own data)

Do the four steps in the weekly report's [Before you start](weekly-report.md#before-you-start-your-own-data): WHOOP developer app and `whoop-mcp auth`, the `whoop` server in your agent (`--scope user` for Claude Code), a sign-in to the agent, and one run by hand before you schedule anything.

## Codex

```bash
mkdir -p ~/whoop-reports
codex exec \
  --sandbox read-only \
  --skip-git-repo-check \
  --ephemeral \
  --output-last-message ~/whoop-reports/whoop-morning-$(date +%Y-%m-%d).md \
  "Write a short morning note in Markdown from my WHOOP data, using only the tools of the MCP server named whoop. Call get_today, then get_baseline_check with baseline_days set to 30. Give the latest recovery score, HRV and resting heart rate, each with its status against my usual range, then the last sleep and the strain so far. Use only numbers the tools return and give no medical advice. Reply with the note only."
```

The flags are the weekly report's, explained in its [Codex section](weekly-report.md#codex): a read-only sandbox, no Git repository needed, no session files on disk, and the final message written to the file.

A scheduled run has no one to answer an approval prompt, so approve the two tools in `~/.codex/config.toml`. If you added the weekly report's tables, `get_baseline_check` is already there; add `get_today`:

```toml
[mcp_servers.whoop.tools.get_today]
approval_mode = "approve"

[mcp_servers.whoop.tools.get_baseline_check]
approval_mode = "approve"
```

For demo mode, add the same tables with `whoop-demo` in place of `whoop`. Why these tables help: [Tool approvals in a run with no one to ask](weekly-report.md#tool-approvals-in-a-run-with-no-one-to-ask).

## Claude Code

```bash
mkdir -p ~/whoop-reports
claude -p "Write a short morning note in Markdown from my WHOOP data, using only the tools of the MCP server named whoop. Call get_today, then get_baseline_check with baseline_days set to 30. Give the latest recovery score, HRV and resting heart rate, each with its status against my usual range, then the last sleep and the strain so far. Use only numbers the tools return and give no medical advice. Reply with the note only." \
  --allowedTools "mcp__whoop__get_today,mcp__whoop__get_baseline_check" \
  --tools "" \
  --permission-mode dontAsk \
  --no-session-persistence \
  --output-format text \
  > ~/whoop-reports/whoop-morning-$(date +%Y-%m-%d).md
```

Only `--allowedTools` differs from the weekly command: it names the two tools this note uses (`mcp__whoop-demo__...` for demo mode). The other flags are explained in the weekly report's [Claude Code section](weekly-report.md#claude-code). Don't add `--bare`: it skips the MCP servers you configured.

If the run fails, Claude Code prints the failure on stdout, so this command would leave it in the note's file. The script writes to a temporary file first and moves a failure message to `logs/` instead.

## The scripts

```text
morning-note.sh  --agent codex|claude [--demo] [--server NAME] [--out-dir DIR] [--prompt FILE] [-- OPTIONS...]
morning-note.ps1 -Agent codex|claude [-Demo] [-Server NAME] [-OutDir DIR] [-PromptFile FILE] [-AgentArgs OPTIONS]
```

- `--agent` picks Codex or Claude Code. The other options, the default folder (`$WHOOP_REPORT_DIR`, else `~/whoop-reports`), the logs, the exit statuses and the owner-only files work as in the weekly report's [scripts](weekly-report.md#the-scripts).
- Each run writes `whoop-morning-YYYY-MM-DD.md` (or `whoop-morning-demo-...`), dated by your computer's local clock. A second run on the same day replaces that day's note.
- `prompt.txt` has two placeholders: `SERVER_NAME` and `TODAY_DATE`, which the scripts fill in.

## When to run it

WHOOP calculates the recovery score when you wake up ([WHOOP's developer docs](https://developer.whoop.com/docs/developing/user-data/recovery)), so a run before that finds the previous morning's numbers. The prompt checks for this: if the latest recovery belongs to an earlier cycle than the current one, or its `score_state` isn't `SCORED`, the note says in its first line that this morning's recovery isn't scored yet.

Schedule the job for a time when you're usually up. If a note says the recovery isn't scored yet, run the script again by hand; it replaces that day's note.

## Schedule it

Schedule it on the computer where you ran `whoop-mcp auth`, while you're signed in to it, for the reasons in the weekly report's [Schedule it](weekly-report.md#schedule-it). The examples run at 07:30 every day.

### Linux and macOS: cron

Run `crontab -e` and add:

```text
PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin
# Every day at 07:30
30 7 * * * /path/to/whoop-mcp/examples/morning-readiness/morning-note.sh --agent codex
```

Use the full path to the script, and `--agent claude` for Claude Code. The weekly report's [cron notes](weekly-report.md#macos-and-linux-cron) apply: `PATH`, `WHOOP_MCP_HOME`, cron's mail and the macOS folders to avoid. cron skips a run while the computer is asleep or off. On a Mac, launchd runs it when the computer wakes.

### macOS: launchd

Apple recommends launchd for timed jobs on macOS and calls cron deprecated. If the Mac is asleep at 07:30, launchd runs the job when it wakes. If the Mac is off, the job waits for the next day.

1. Run the script by hand once, so `~/whoop-reports/logs` exists.
2. Copy the job to your LaunchAgents folder:

    ```bash
    cp examples/morning-readiness/local.whoop-mcp.morning-note.plist ~/Library/LaunchAgents/
    ```

3. Edit the copy. Use full paths: set the script's path to where you cloned whoop-mcp, and replace `/Users/YOU` in the two log paths with your home folder (`echo $HOME`). Change `codex` to `claude` for Claude Code, and `Hour` and `Minute` for another time. If `command -v codex claude uvx` shows a folder that isn't in the job's `PATH`, add it there.
4. Check the file and load the job:

    ```bash
    plutil -lint ~/Library/LaunchAgents/local.whoop-mcp.morning-note.plist
    launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.whoop-mcp.morning-note.plist
    ```

- To run it now: `launchctl kickstart gui/$(id -u)/local.whoop-mcp.morning-note`.
- To change it, unload it with `launchctl bootout gui/$(id -u)/local.whoop-mcp.morning-note`, edit the file, then run the `bootstrap` command again. To remove it, unload it and delete the file.
- The job belongs to your login session, so it runs only while you're logged in.
- Each run adds one line to `~/whoop-reports/logs/launchd.log`: where the note went, or which log to read. The line holds no WHOOP numbers.
- If you set `WHOOP_MCP_HOME` or `XDG_CONFIG_HOME` in your shell, add the same under `EnvironmentVariables`, or the server won't find your tokens.

### Windows: Task Scheduler

In a PowerShell window, as yourself:

```powershell
$script = 'C:\whoop-mcp\examples\morning-readiness\morning-note.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$script`" -Agent codex"
$trigger = New-ScheduledTaskTrigger -Daily -At '07:30'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
Register-ScheduledTask -TaskName 'WHOOP morning note' -Action $action -Trigger $trigger -Settings $settings -Principal $principal
```

- Set `$script` to where you cloned the repository, and use `-Agent claude` for Claude Code. The escaped quotes around the path let it contain spaces.
- `-StartWhenAvailable` lets Task Scheduler start the task after its time has passed, for example when the computer was off at 07:30.
- `-ExecutionTimeLimit` gives a run 30 minutes to finish, instead of Task Scheduler's default of three days.
- `-LogonType Interactive` runs the task only while you're logged on, as you, so it finds your tokens in `%APPDATA%\whoop-mcp` and your agent's sign-in.
- To run it now: `Start-ScheduledTask -TaskName 'WHOOP morning note'`. To see when it last ran: `Get-ScheduledTaskInfo -TaskName 'WHOOP morning note'`. To remove it: `Unregister-ScheduledTask -TaskName 'WHOOP morning note'`, which asks you to confirm.
- The weekly report's `schtasks` command also works with `/sc daily /st 07:30` in place of `/sc weekly /d SUN /st 20:00`, but `schtasks /create` has no switch for starting a missed run later.

## Privacy

The weekly report's [Privacy](weekly-report.md#privacy) notes apply as written: notes and logs are health data and stay in your reports folder unless you send them somewhere, the agent's model provider sees the tool results, no token leaves your machine, and nothing writes to WHOOP.

A daily job adds a note and a log every day. To delete morning notes and their logs older than 30 days:

```bash
find ~/whoop-reports -name 'whoop-morning-*' -mtime +30 -delete
```

```powershell
Get-ChildItem "$HOME\whoop-reports" -Recurse -Filter 'whoop-morning-*' | Where-Object LastWriteTime -lt (Get-Date).AddDays(-30) | Remove-Item
```

## If it doesn't work

The weekly report's [If it doesn't work](weekly-report.md#if-it-doesnt-work) covers the agent not being on `PATH`, a missing `whoop-mcp auth`, tools Claude Code didn't allow, MCP tool calls Codex cancelled and a slow first server start. Also:

- **The note says this morning's recovery isn't scored yet**: the run came before WHOOP scored it. Run the script again later, or move the schedule. See [When to run it](#when-to-run-it).
- **launchd runs nothing**: `launchctl print gui/$(id -u)/local.whoop-mcp.morning-note` shows the job's state and last exit status. Read `~/whoop-reports/logs/launchd.log` and the newest log next to it.
- **Task Scheduler runs nothing**: `Get-ScheduledTaskInfo -TaskName 'WHOOP morning note'` shows the last run. The script's own logs are in `%USERPROFILE%\whoop-reports\logs`.

## Sources

Checked Dec 2026. The Codex and Claude Code flags are the ones the [weekly report](weekly-report.md#sources) uses, checked again against these pages.

- Codex command line options (`codex exec` flags): https://learn.chatgpt.com/docs/developer-commands?surface=cli
- Codex non-interactive mode: https://learn.chatgpt.com/docs/non-interactive-mode
- Codex MCP configuration (`approval_mode`): https://learn.chatgpt.com/docs/extend/mcp
- Claude Code headless mode: https://code.claude.com/docs/en/headless
- Claude Code CLI flags: https://code.claude.com/docs/en/cli-reference
- Claude Code permission rules for MCP tools: https://code.claude.com/docs/en/permissions
- WHOOP recovery, cycles and the API reference: https://developer.whoop.com/docs/developing/user-data/recovery, https://developer.whoop.com/docs/developing/user-data/cycle, https://developer.whoop.com/api/
- launchd timed jobs and sleep: https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/ScheduledJobs.html
- `launchd.plist` and `launchctl` manual pages: `man launchd.plist`, `man launchctl` on a Mac
- PowerShell ScheduledTasks module (`New-ScheduledTaskSettingsSet`, `New-ScheduledTaskPrincipal`, `Register-ScheduledTask`): https://learn.microsoft.com/powershell/module/scheduledtasks
- Task Scheduler logon types: https://learn.microsoft.com/windows/win32/taskschd/principal-logontype
- `schtasks /create`: https://learn.microsoft.com/windows-server/administration/windows-commands/schtasks-create
