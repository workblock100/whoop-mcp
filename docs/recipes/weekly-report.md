# Recipe: a weekly report on a schedule

Once a week, your computer runs Codex or Claude Code with no chat window. The agent calls three read-only WHOOP MCP tools and writes a Markdown report to a file in your home folder:

- `get_weekly_summary`: one row per calendar week (recovery, HRV, resting heart rate, sleep, strain, workouts).
- `get_sleep_debt`: hours asleep against sleep need, night by night.
- `get_baseline_check`: the latest recovery against your own recent baseline.

Everything runs on your own machine, where `whoop-mcp auth` saved your tokens. There is no hosted service and no secret to store anywhere else.

This is an independent project, not affiliated with or endorsed by WHOOP, Inc. The report repeats your own numbers. It isn't health or medical advice.

The ready-made scripts are in [examples/weekly-report/](../../examples/weekly-report/):

| File | What it does |
|---|---|
| [`codex-weekly-report.sh`](../../examples/weekly-report/codex-weekly-report.sh) | Runs `codex exec` (macOS, Linux) |
| [`claude-weekly-report.sh`](../../examples/weekly-report/claude-weekly-report.sh) | Runs `claude -p` (macOS, Linux) |
| [`weekly-report.ps1`](../../examples/weekly-report/weekly-report.ps1) | Either agent on Windows: `-Agent codex` or `-Agent claude` |
| [`prompt.txt`](../../examples/weekly-report/prompt.txt) | The prompt all three send. Edit it to change the report |

## Try it without a WHOOP account

[Demo mode](../demo.md) serves made-up data for a fictional person through the same tools, so you can run the whole recipe before you set anything else up.

1. Add the demo server to your agent, with the commands in [Demo mode](../demo.md#add-it-to-your-client). For Claude Code, add `--scope user` so a scheduled run finds it from any folder:

    ```bash
    claude mcp add --transport stdio --scope user whoop-demo -- uvx mcp-whoop demo
    ```

2. Run a script with `--demo` (on Windows, `-Demo`):

    ```bash
    examples/weekly-report/codex-weekly-report.sh --demo
    examples/weekly-report/claude-weekly-report.sh --demo
    ```

    ```powershell
    .\examples\weekly-report\weekly-report.ps1 -Agent codex -Demo
    ```

The report lands in `~/whoop-reports/whoop-weekly-demo-YYYY-MM-DD.md` and says in its first line that the data is sample data.

## Before you start (your own data)

1. Do steps 1 and 2 of the [Quickstart](../../README.md#quickstart-about-5-minutes): create your WHOOP developer app and run `whoop-mcp auth` once.
2. Add the `whoop` server to your agent: [Codex](../clients/codex.md) or [Claude Code](../clients/claude-code.md). For Claude Code, use `--scope user`.
3. Sign in to the agent once in a terminal: `codex login` for Codex, or run `claude` and sign in. A scheduled run uses the same sign-in.
4. Run the script by hand once and read the report before you schedule it.

## Codex

### The command

```bash
mkdir -p ~/whoop-reports
codex exec \
  --sandbox read-only \
  --skip-git-repo-check \
  --ephemeral \
  --output-last-message ~/whoop-reports/whoop-weekly-$(date +%Y-%m-%d).md \
  "Write my weekly WHOOP report in Markdown, using only the tools of the MCP server named whoop. Call get_weekly_summary with weeks set to 4, get_sleep_debt with nights set to 7, and get_baseline_check with baseline_days set to 30. Compare this week with the earlier weeks, show sleep against sleep need, and give each metric's status against my baseline. Use only numbers the tools return and give no medical advice. Reply with the report only."
```

`codex exec` runs one task with no chat window, streams its progress to stderr and prints only the final message to stdout. It loads the MCP servers in `~/.codex/config.toml`, the same file the interactive CLI uses (unless you pass `--ignore-user-config`).

| Flag | Why |
|---|---|
| `--sandbox read-only` | Commands Codex runs may read files but not change them. The report needs neither; the prompt in `prompt.txt` also tells it not to. This is the default for `codex exec`, written out so a `sandbox_mode` in your config can't widen it |
| `--skip-git-repo-check` | `codex exec` refuses to run outside a Git repository without it, and a reports folder isn't one |
| `--ephemeral` | Keeps Codex from saving the session's files to disk. They would hold your WHOOP data |
| `--output-last-message`, `-o` | Writes Codex's final message, the report, to this file |

[`codex-weekly-report.sh`](../../examples/weekly-report/codex-weekly-report.sh) runs this command with the prompt from `prompt.txt`, adds `--color never`, writes Codex's progress output to `~/whoop-reports/logs/`, and keeps the report only if Codex exits with status 0.

### Tool approvals in a run with no one to ask

In a non-interactive run, an action that needs a new approval fails, because nobody can answer the prompt. Every WHOOP MCP tool is marked read-only (`readOnlyHint`). With Codex's default approval mode for MCP tools, `auto`, a tool that advertises a read-only annotation runs without a prompt.

To make that explicit, and to keep the report working if you later set a stricter default for the server, approve the three tools in `~/.codex/config.toml`:

```toml
[mcp_servers.whoop.tools.get_weekly_summary]
approval_mode = "approve"

[mcp_servers.whoop.tools.get_sleep_debt]
approval_mode = "approve"

[mcp_servers.whoop.tools.get_baseline_check]
approval_mode = "approve"
```

For demo mode, add the same three tables with `whoop-demo` in place of `whoop`. `approval_mode` (per tool) and `default_tools_approval_mode` (per server) take `auto`, `prompt`, `writes` or `approve`; `approve` runs the tool without asking.

If the log says an MCP tool call was cancelled, check that these tables are in the `config.toml` Codex reads, then update Codex. [openai/codex#24135](https://github.com/openai/codex/issues/24135) reports `codex exec` cancelling MCP tool calls on an older release.

## Claude Code

### The command

```bash
mkdir -p ~/whoop-reports
claude -p "Write my weekly WHOOP report in Markdown, using only the tools of the MCP server named whoop. Call get_weekly_summary with weeks set to 4, get_sleep_debt with nights set to 7, and get_baseline_check with baseline_days set to 30. Compare this week with the earlier weeks, show sleep against sleep need, and give each metric's status against my baseline. Use only numbers the tools return and give no medical advice. Reply with the report only." \
  --allowedTools "mcp__whoop__get_weekly_summary,mcp__whoop__get_sleep_debt,mcp__whoop__get_baseline_check" \
  --tools "" \
  --permission-mode dontAsk \
  --no-session-persistence \
  --output-format text \
  > ~/whoop-reports/whoop-weekly-$(date +%Y-%m-%d).md
```

`claude -p` runs one prompt with no chat window and prints the answer to stdout, which the command saves as the report. It connects the MCP servers you added with `claude mcp add`; a server at user scope is found from any folder.

| Flag | Why |
|---|---|
| `--allowedTools "mcp__whoop__..."` | These three tools run without a permission prompt. An MCP tool's name in a permission rule is `mcp__<server>__<tool>`, so for demo mode use `mcp__whoop-demo__...` |
| `--tools ""` | No built-in tools: no shell commands, no file reads or edits. MCP tools aren't affected |
| `--permission-mode dontAsk` | Denies any other call that would need a prompt, instead of waiting for an answer that never comes |
| `--no-session-persistence` | Keeps Claude Code from saving the session to disk. It would hold your WHOOP data |
| `--output-format text` | Plain text on stdout, the default, written out because the report is stdout |

Don't add `--bare` here. Bare mode skips the MCP servers you configured and doesn't use your subscription sign-in.

Claude Code exits with a non-zero status when the run fails, and prints the failure (for example, a missing sign-in) on stdout. [`claude-weekly-report.sh`](../../examples/weekly-report/claude-weekly-report.sh) runs this command with the prompt from `prompt.txt`, writes to a temporary file first, and on failure moves the message to `~/whoop-reports/logs/` instead of leaving it where the report would be.

## The scripts

```text
codex-weekly-report.sh  [--demo] [--server NAME] [--out-dir DIR] [--prompt FILE] [-- OPTIONS...]
claude-weekly-report.sh [--demo] [--server NAME] [--out-dir DIR] [--prompt FILE] [-- OPTIONS...]
weekly-report.ps1 -Agent codex|claude [-Demo] [-Server NAME] [-OutDir DIR] [-PromptFile FILE] [-AgentArgs OPTIONS]
```

- `--demo` uses the `whoop-demo` server. `--server` names another, for example if you called yours something else.
- `--out-dir` defaults to `$WHOOP_REPORT_DIR`, else `~/whoop-reports` (`%USERPROFILE%\whoop-reports` on Windows).
- Options after `--` (or in `-AgentArgs`) go to `codex exec` or `claude`, for example `-- --model sonnet` for Claude Code.
- Each run writes `whoop-weekly-YYYY-MM-DD.md` (or `whoop-weekly-demo-...`) and appends to a log in `logs/`. A second run on the same day replaces that day's report.
- Exit status: 0 when the report was written, 127 when the agent isn't on `PATH`, otherwise the agent's own status (1 if it exited 0 but wrote nothing).
- The bash scripts create files and folders readable only by you (`umask 077`). They are written for the `/bin/bash` 3.2 that macOS ships as well as newer bash.

## Schedule it

Schedule the run on the computer where you ran `whoop-mcp auth`, while you're signed in to it. The tokens, the agent's sign-in and the reports all stay there. Don't move this to GitHub Actions or another hosted runner: it would need your WHOOP tokens and your agent's credentials there.

`get_weekly_summary` uses calendar weeks that start on Monday in UTC. The prompt handles a run early in a new week by reporting the week before, so any day works. The examples use Sunday at 20:00.

### macOS and Linux: cron

Run `crontab -e` and add:

```text
PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin
# Every Sunday at 20:00
0 20 * * 0 /path/to/whoop-mcp/examples/weekly-report/codex-weekly-report.sh
```

- Use the full path to the script, and `claude-weekly-report.sh` for Claude Code.
- cron starts jobs with a short `PATH`. The scripts add `~/.local/bin`, `/opt/homebrew/bin` and `/usr/local/bin`. If `command -v codex claude uvx` shows another folder, add it to the `PATH=` line; cron doesn't expand `$HOME` there.
- If your shell sets `WHOOP_MCP_HOME` or `XDG_CONFIG_HOME`, set the same in the crontab, or the server won't find your tokens.
- cron skips runs while the computer is asleep or off. It doesn't catch up later.
- The script prints one line when it succeeds or fails and puts everything else, which can hold health data, in `~/whoop-reports/logs/`. So cron's own mail, if your system sends it, carries no WHOOP numbers.
- On macOS, keep the reports folder outside Desktop, Documents and Downloads. macOS protects those folders, and cron may not be allowed to write there.

### Windows: Task Scheduler

In a Command Prompt or PowerShell window:

```text
schtasks /create /tn "WHOOP weekly report" /sc weekly /d SUN /st 20:00 /tr "powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\whoop-mcp\examples\weekly-report\weekly-report.ps1 -Agent codex"
```

- Replace `C:\whoop-mcp` with where you cloned the repository, and `-Agent codex` with `-Agent claude` for Claude Code. Keep the path free of spaces, or the `/tr` value needs escaped quotes.
- The task runs as you, so it finds your tokens in `%APPDATA%\whoop-mcp` and your agent's sign-in.
- `-ExecutionPolicy Bypass` applies to that one PowerShell process only. Windows doesn't run PowerShell scripts by default on desktop editions.
- To run it now: `schtasks /run /tn "WHOOP weekly report"`. To remove it: `schtasks /delete /tn "WHOOP weekly report"`.
- The script is written for both Windows PowerShell 5.1 (`powershell.exe`) and PowerShell 7 (`pwsh.exe`).

## Privacy

- **The report is health data.** It holds your recovery, HRV, heart rate, sleep and training numbers. It stays in your reports folder on your machine unless you send it somewhere: email, cloud sync, a chat. A folder that a sync service watches (Dropbox, iCloud Drive, OneDrive) counts as sending it.
- **The logs can hold the same numbers**, because Codex's progress output can include tool results. They are in `logs/` next to the reports, readable only by you. Delete old reports and logs when you no longer need them.
- **The agent's model sees your data.** To write the report, the agent sends the tool results to its model provider (OpenAI for Codex and Anthropic for Claude Code, unless you set up another), as in any chat where you use WHOOP MCP. `--ephemeral` and `--no-session-persistence` keep the session off your disk; they don't change what the provider receives.
- **No secrets leave your machine.** Your WHOOP tokens stay in the folder `whoop-mcp auth` wrote them to. Nothing in the scripts, the crontab or the scheduled task holds a token or password.
- **Read-only, start to finish.** The WHOOP MCP tools only read. The commands above also stop the agent from changing files: a read-only sandbox for Codex, no built-in tools for Claude Code.

## If it doesn't work

- **`command not found` or exit status 127 from cron or Task Scheduler**: the agent isn't on the job's `PATH`. See the `PATH` note above.
- **The report says a tool failed and mentions `whoop-mcp auth`**: run `whoop-mcp doctor` in a terminal to check your credentials and tokens, then `whoop-mcp auth` if it asks you to.
- **Claude Code says the tools weren't allowed**: the server name in `--allowedTools` must match `claude mcp list`. Pass `--server NAME` to the script if yours isn't `whoop`.
- **Codex says an MCP tool call was cancelled**: see [Tool approvals](#tool-approvals-in-a-run-with-no-one-to-ask).
<<<<<<< HEAD
- **Codex gives up while the server is starting**: the first start downloads the package. Add `startup_timeout_sec = 30` under `[mcp_servers.whoop]`.
=======
- **Codex gives up while the server is starting**: the first start downloads the package. Add `startup_timeout_sec = 60` under `[mcp_servers.whoop]`.
>>>>>>> origin/main

## Sources

Checked Dec 2026. The old developers.openai.com/codex addresses redirect to learn.chatgpt.com.

- Codex non-interactive mode: https://learn.chatgpt.com/docs/non-interactive-mode
- Codex command line options (`codex exec` flags): https://learn.chatgpt.com/docs/developer-commands?surface=cli
- Codex MCP configuration (`approval_mode`, `default_tools_approval_mode`): https://learn.chatgpt.com/docs/extend/mcp
- Codex configuration reference: https://learn.chatgpt.com/docs/config-file/config-reference
- Codex approvals and sandboxing: https://learn.chatgpt.com/docs/agent-approvals-security
- Codex source for the MCP approval modes: [`codex-rs/core/src/mcp_tool_call.rs`](https://github.com/openai/codex/blob/main/codex-rs/core/src/mcp_tool_call.rs)
- Claude Code headless mode: https://code.claude.com/docs/en/headless
- Claude Code CLI flags: https://code.claude.com/docs/en/cli-reference
- Claude Code permission rules for MCP tools: https://code.claude.com/docs/en/permissions
- `schtasks /create`: https://learn.microsoft.com/windows-server/administration/windows-commands/schtasks-create
