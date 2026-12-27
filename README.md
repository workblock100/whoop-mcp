# WHOOP MCP

[![Tests](https://github.com/workblock100/whoop-mcp/actions/workflows/tests.yml/badge.svg)](https://github.com/workblock100/whoop-mcp/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/mcp-whoop)](https://pypi.org/project/mcp-whoop/)
[![PyPI install](https://github.com/workblock100/whoop-mcp/actions/workflows/pypi-smoke.yml/badge.svg)](https://github.com/workblock100/whoop-mcp/actions/workflows/pypi-smoke.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/workblock100/whoop-mcp?quickstart=1)
[![WHOOP MCP on Glama](https://glama.ai/mcp/servers/workblock100/whoop-mcp/badges/score.svg)](https://glama.ai/mcp/servers/workblock100/whoop-mcp)

WHOOP MCP lets WHOOP members ask Claude, Codex, Cursor or any other [MCP](https://modelcontextprotocol.io/) client about their own recovery, sleep, HRV, strain and workouts, read from the official [WHOOP v2 API](https://developer.whoop.com/api/).

The PyPI package for this project is [`mcp-whoop`](https://pypi.org/project/mcp-whoop/). The `whoop-mcp` package on PyPI is a different project.

**Read-only and local.** It signs in through WHOOP's own OAuth page, asks for read access only, runs on your computer and stores no health data. An independent project, not affiliated with WHOOP. More in [privacy](docs/privacy.md), [security](SECURITY.md) and the [threat model](docs/threat-model.md).

<!-- mcp-name: io.github.workblock100/whoop-mcp -->

![Demo on sample data: adding the demo server to Claude Code, then two questions and what the server returns](docs/assets/demo.gif)

Sample data for a made-up person. The terminal lines are copied from the project's CI runs, and the tool results from the recorded [sample session](docs/sample-session.md), trimmed. The animation's "Every tool result says so" is too broad: the demo appends a separate sample-data text notice, and a client or model using only structured content may not receive it. Separately, the animation may show an older version; see [PyPI](https://pypi.org/project/mcp-whoop/) for the latest release.

Ask "How was my week?" and a typical client calls `get_weekly_summary` with `{"weeks": 2}`, then answers in its own words from what the server returns, trimmed here to three fields. This is demo data for a made-up person, from a recorded run of `whoop-mcp demo`; the whole run is in the [sample session](docs/sample-session.md).

```json
{"weeks": 2, "rows": [
  {"week_start": "2026-11-16", "avg_recovery_score": 61.3, "avg_hrv_rmssd_milli": 58.6},
  {"week_start": "2026-11-23", "avg_recovery_score": 69.0, "avg_hrv_rmssd_milli": 63.2}
]}
```

## Try it in one minute

[See how high-strain days compare with the following night's sleep and recovery](docs/example-output.md#get_strain_vs_next_nightdays60) using fictional data. No installation required.

**No WHOOP account needed:** `uvx mcp-whoop demo` runs a stdio server. Its demo data client generates fictional samples in memory instead of requesting them from WHOOP; no WHOOP sign-in is needed. `uvx` may download the package before the server starts. Your MCP client receives sample results; depending on the client, model and settings, those results may also reach a model provider. With [uv](https://docs.astral.sh/uv/) installed ([how](#install-uv-first)), add it to your client:

- Claude Code: `claude mcp add --transport stdio whoop-demo -- uvx mcp-whoop demo`
- Codex: `codex mcp add whoop-demo -- uvx mcp-whoop demo`
- Claude Desktop: `uvx mcp-whoop add claude-desktop --demo`, then restart Claude Desktop. `add` needs version 0.2.1 or later ([details](docs/clients/README.md#one-command)).

Then ask "How was my week?". The demo server appends a separate sample-data text block to returned tool results, leaving structured content unchanged. A client or model using only structured content may not receive the notice. Running `uvx mcp-whoop --version` once beforehand may make the later start quicker. [Demo mode](docs/demo.md) has the Cursor snippet and the config-file forms.

**With your own data** it takes about 5 minutes: create a WHOOP developer app, run `uvx mcp-whoop auth` once to sign in, then add `uvx mcp-whoop` to your client. The [Quickstart](#quickstart-about-5-minutes) below has each step.

## Quickstart (about 5 minutes)

You need a WHOOP account, a terminal and [uv](https://docs.astral.sh/uv/). You don't need to install Python first: uv downloads one when your computer has none it can use. The package is `mcp-whoop` on PyPI.

### Install uv first

macOS and Linux, in Terminal:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Windows, in PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Other ways, such as Homebrew or WinGet, are on [uv's installation page](https://docs.astral.sh/uv/getting-started/installation/). The installer says `everything's installed!`, then that you need to restart your shell.

**So open a new terminal window.** The one you installed from can't find `uvx` yet: there it says the command isn't found, or on Windows isn't recognized. In the new one, run:

```bash
uvx mcp-whoop --version
```

You should see `whoop-mcp 0.2.0`, or a newer version, on the last line. The first run downloads the package (and Python, if needed), so it takes longer than later ones.

With uv, type `uvx mcp-whoop` wherever these docs say `whoop-mcp`: for example `uvx mcp-whoop doctor` for `whoop-mcp doctor`. uvx runs the package without installing a `whoop-mcp` command, so `whoop-mcp` on its own isn't found.

### 1. Create your WHOOP developer app

Each user brings their own app, so no WHOOP credentials ever live in this repo. WHOOP's [Getting Started](https://developer.whoop.com/docs/developing/getting-started/) page describes the same steps.

![What to enter in your WHOOP developer app: the dashboard address, the Redirect URL http://localhost:8765/callback, the six read scopes plus offline, and then uvx mcp-whoop auth](docs/assets/whoop-app-values.png)

1. Sign in to the [WHOOP Developer Dashboard](https://developer-dashboard.whoop.com) with the same sign-in as your WHOOP account.
2. Before your first app, the dashboard asks you to create a team. Any name works.
3. Create an app. Under redirect URLs, add exactly `http://localhost:8765/callback`: `http`, not `https`, with no slash at the end.
4. Tick all six read scopes: profile, body measurement, cycles, recovery, sleep, workout. If the list also offers `offline`, tick it too: without that scope WHOOP issues no refresh token, and you'd have to sign in again each time the short-lived access token expires.
5. WHOOP's form may also ask for an app name, contact email and privacy policy URL. Its [App Approval](https://developer.whoop.com/docs/developing/app-approval/) page asks for these to be filled in and accurate when you request more members than the Sandbox tier allows, which a personal app doesn't need.
6. Click **Create** at the bottom of the form. WHOOP shows the app's Client ID and Client Secret. Keep them handy, and keep the Secret to yourself. You can see both again by opening the app from the Apps section.

New apps start on WHOOP's Sandbox tier, which allows up to 10 WHOOP members to connect, with no request to WHOOP. A personal app only ever has one: you.

### 2. Connect your account (one time)

```bash
uvx mcp-whoop auth
```

It first lists what your WHOOP app needs, the same values as step 1:

```text
No WHOOP app yet? Create one in the WHOOP Developer Dashboard: https://developer-dashboard.whoop.com
Your WHOOP app's Redirect URL must be exactly: http://localhost:8765/callback
Tick these scopes: read:profile, read:body_measurement, read:cycles, read:sleep, read:recovery, read:workout, plus offline if the list offers it, so you stay signed in.
Then paste the app's Client ID and Client Secret.
```

Paste the Client ID and press Enter, then paste the Client Secret and press Enter. The Secret prompt shows nothing as you type or paste; that's expected. You should then see:

```text
Saved credentials to /Users/you/.config/whoop-mcp/credentials.json (readable only by you).
Open this link to approve read-only access:
https://api.prod.whoop.com/oauth/oauth2/auth?...
Waiting for WHOOP (5 minutes). If WHOOP shows an error page instead of asking you to approve, press Ctrl+C to see what to fix.
```

Your browser opens WHOOP's consent page (if it doesn't, open the link yourself). Approve it, and the terminal says `Connected. Tokens saved to ...`. The tokens go in your config folder, readable only by you: `~/.config/whoop-mcp` on macOS and Linux, `%APPDATA%\whoop-mcp` on Windows.

The browser's `Connected` page means WHOOP's reply was received; it does not by itself confirm that sign-in succeeded. Check the terminal for `Connected. Tokens saved to ...`.

Check it with `uvx mcp-whoop doctor`. Once you're signed in, its last line is `WHOOP API:     OK, read-only access works`. Before you sign in, it stops early and says what's missing, which is expected:

```text
whoop-mcp 0.3.0
Config folder: /Users/you/.config/whoop-mcp
Credentials:   missing (run whoop-mcp auth)
Tokens:        missing (run whoop-mcp auth)
```

**Prefer pipx?** It needs Python 3.11 or newer. Install pipx [as its docs say](https://pipx.pypa.io/stable/installation/), including `pipx ensurepath`, and open a new terminal. Then `pipx install mcp-whoop` installs a `whoop-mcp` command: check it with `whoop-mcp --version`, then run `whoop-mcp auth`.

**Install from source.** To run unreleased changes from `main`, use `uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp` wherever this guide says `uvx mcp-whoop`, or `pipx install git+https://github.com/workblock100/whoop-mcp`.

### 3. Add it to your MCP client

**One command** (version 0.2.1 or later): `uvx mcp-whoop add claude-desktop`, or `cursor`, `vscode`, `codex` or `claude-code` (`whoop-mcp add ...` if you installed with pipx). For Claude Desktop, Cursor and VS Code it saves a backup of the client's config file, adds the `whoop` entry and keeps everything else; then restart the client. For Codex and Claude Code it prints the one-line command to run. `--dry-run` shows the change first ([details](docs/clients/README.md#one-command)). The manual ways follow.

Client guides: step-by-step setup for Codex, Claude Code, Claude Desktop, Cursor, VS Code and claude.ai is in [docs/clients/](docs/clients/). VS Code uses a different format from the snippets below.

One-click options: a [Claude Desktop extension](docs/clients/claude-desktop.md#one-click-install) and install links for [Cursor](docs/clients/cursor.md#one-click-install) and [VS Code](docs/clients/vscode.md#one-click-install).

**Codex CLI**

```bash
codex mcp add whoop -- uvx mcp-whoop
```

or in `~/.codex/config.toml`:

```toml
[mcp_servers.whoop]
command = "uvx"
args = ["mcp-whoop"]
```

or as a [Codex plugin](docs/clients/codex.md#option-1-the-plugin), with a weekly review skill: `codex plugin marketplace add workblock100/whoop-mcp`, then `codex plugin add whoop-mcp@whoop-mcp`.

**Claude Code**

```bash
claude mcp add whoop -- uvx mcp-whoop
```

This adds it for the folder you run the command in, Claude Code's default `local` scope. To have it in every folder, add `--scope user` before `whoop` ([scopes](docs/clients/claude-code.md#pick-a-scope)).

Or as a [Claude Code plugin](docs/clients/claude-code.md#or-install-the-plugin), with the same skill: `/plugin marketplace add workblock100/whoop-mcp`, then `/plugin install whoop-mcp@whoop-mcp`.

**Claude Desktop** (`claude_desktop_config.json`) and **Cursor** (`~/.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "whoop": {
      "command": "uvx",
      "args": ["mcp-whoop"]
    }
  }
}
```

`uvx mcp-whoop config` prints these snippets too. Version 0.2.0 prints them in the install-from-source form, `uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp`, which also needs [Git](https://git-scm.com/install/); the snippets above don't. Installed with pipx and no uv? Use `whoop-mcp` as the command, with no `args`: for example `codex mcp add whoop -- whoop-mcp`.

Copy-ready config files for each client, and a short Python script that calls the server with the official MCP SDK, are in [examples/](examples/).

## What you can ask

- "How has my HRV moved over the last 30 days, and is my resting heart rate trending down?"
- "Give me a week-by-week table of my recovery, sleep and strain for the last two months."
- "On nights after my hardest days, do I sleep less and wake up with lower recovery and HRV?"
- "How far short of my sleep need was I over the last two weeks?"
- "Is this morning's HRV inside my usual range?"

More: [example questions](docs/example-questions.md) grouped by theme, and a [prompt cookbook](docs/cookbook.md) with the tool calls and fields behind 20 questions.

## Tools

`get_trends` and `get_weekly_summary` page through up to 90 days or 26 weeks on the server and return a short summary in one call, instead of every raw record.

| Tool | What it returns |
|---|---|
| `get_today` | Today's cycle (strain so far), latest recovery, last sleep |
| `get_trends(days)` | Averages, ranges and direction for recovery, HRV, resting HR, sleep, strain and workouts, up to 90 days |
| `get_weekly_summary(weeks)` | One row per ISO week (Monday start, UTC): recovery, HRV, resting HR, sleep, strain and workouts, up to 26 weeks |
| `get_strain_vs_next_night(days)` | Next-night sleep and next-morning recovery after your high-strain days (top third) compared with other days, up to 90 days. A correlation, not a cause |
| `get_sleep_debt(nights)` | WHOOP's sleep need against hours asleep, night by night, with hours short, up to 90 nights |
| `get_baseline_check(baseline_days)` | The latest recovery score, HRV, resting HR, SpO2 and skin temp against your own previous 7 to 90 days. Not a medical alert |
| `get_sleep_timing(nights)` | Average and spread of your local sleep start and wake times, 5 to 90 nights |
| `get_sleep_stages(nights)` | Minutes of light, deep (slow wave), REM and awake per night and on average, with each stage's share of time in bed, up to 90 nights |
| `get_workout_breakdown(days)` | Workouts by sport: count, minutes, strain, kilojoules and time in each heart rate zone, with totals, up to 90 days |
| `get_recent_recovery`, `get_recent_sleep`, `get_recent_cycles`, `get_recent_workouts` | Raw records, one page of up to 25 per call, with `next_token` for the next page |
| `get_recovery_for_cycle`, `get_cycle`, `get_sleep`, `get_workout` | One record by id |
| `get_profile`, `get_body_measurements` | Name and email; height, weight, max HR |

Every tool is marked read-only for clients that show tool annotations. The server also offers one resource, `whoop://glossary`: what each metric means, its API field and its unit.

## Weekly check-in

In a client that supports MCP prompts, choose **Weekly WHOOP check-in** (`weekly_check_in`).
The prompt requires version 0.3.0 or later. Check with `uvx mcp-whoop --version`.
Opening the prompt reads no WHOOP data. Sending it asks your client to run the read-only tools.
The demo version uses fictional data.

On older versions or in a client without a prompt menu, ask the same question directly.

> Compare my last 7 days against my 28-day average for recovery, HRV, resting heart rate,
> hours asleep and strain. Include this week in both windows. List my workouts in UTC,
> flag missing data and summarize what changed.

## Documentation

[Browse the documentation](https://workblock100.github.io/whoop-mcp/) or [ask a setup question](https://github.com/workblock100/whoop-mcp/issues/new?template=question.yml). Keep personal data, tokens and private connector URLs out of public issues.

| Page | What's there |
|---|---|
| [Client guides](docs/clients/) | Setup for Codex, Claude Code, Claude Desktop, Cursor, VS Code and claude.ai |
| [examples/](examples/) | Copy-ready client configs, a Python MCP client and an [OpenAI Agents SDK example](examples/openai-agents/) |
| [Demo mode](docs/demo.md) | `whoop-mcp demo` snippets for Codex, Claude Code, Claude Desktop and Cursor, and how to use the demo in tests |
| [Metrics glossary](docs/glossary.md) | What each WHOOP metric means, its API field and its unit |
| [Recipes](docs/recipes/weekly-report.md) | A [weekly report](docs/recipes/weekly-report.md) and a [morning note](docs/recipes/morning-readiness.md) from Codex or Claude Code on a schedule |
| [Prompt cookbook](docs/cookbook.md) | 20 questions with their tool calls and returned fields, and what the WHOOP API can't answer |
| [Why the summary tools matter](docs/why-summaries.md) | A measurement on invented data: a 30-day question about recovery, sleep, strain and workouts is about 66 KB of raw JSON from 8 list-tool calls, against about 1.4 KB from one `get_trends` call (about 49 times less). The saving is smaller for one collection or a short window |
| [Troubleshooting](docs/troubleshooting.md) | Each message whoop-mcp shows, with its cause and fix |
| [FAQ](docs/faq.md) | Short answers: cost, clients, what is stored, removal |
| [Hosted mode with Docker](docs/hosted-docker.md) | Run the published image behind HTTPS for claude.ai |
| [Privacy](docs/privacy.md) and [threat model](docs/threat-model.md) | What is read, where it goes, what is stored, and the risks in each mode |
| [MCP Inspector](docs/inspector.md) and [Codespaces](docs/codespaces.md) | Test the server by hand, or try it in the browser with nothing installed |
| [Architecture](docs/architecture.md) | How a tool call reaches WHOOP, where tokens live, how to add a tool |
| [How it compares](docs/compare.md) | This project next to other WHOOP MCP servers |

## Privacy and security

- **Where it runs:** on your machine. No server to rent and no tunnel: after one sign-in, your MCP client starts it as needed. For claude.ai web and mobile, use [hosted mode](#hosted-mode-claudeai-web-and-mobile) instead.
- **Where your data goes:** From WHOOP's API to the server process and then to your MCP client. In local mode, the server process runs on your machine. The MCP client may send results to a model provider, or be a provider's service itself. Check your client's and model provider's policies and settings, including how chats may be stored or used for model training. The server's own code has no telemetry. WHOOP requests may pass through a proxy configured by the system running the server. See [privacy](docs/privacy.md) for details.
- **What is stored:** your WHOOP OAuth tokens and your app's Client ID and Secret (`whoop-mcp auth` saves them even when you give them as environment variables), in your config folder. Both files are owner-only: mode 0600 on macOS and Linux, and on Windows an access list that lets only your account and SYSTEM open them. No health data is cached or written to disk.
- **Scopes:** read-only scopes plus `offline` (needed to refresh tokens). There are no write tools.
- **Remove everything:** `whoop-mcp logout --all`, then revoke the app's access in WHOOP if you like.
- **Not medical advice.** This tool returns your data. It does not diagnose or advise.

See [SECURITY.md](SECURITY.md) to report a vulnerability.

## Hosted mode (claude.ai web and mobile)

Hosted mode runs one HTTPS server for one WHOOP account. For a new deployment, follow
the [Render guide](docs/hosted-render.md) to send the connector key in a header with
`MCP_AUTH_MODE=bearer`. This keeps the key out of request paths. Bearer mode requires version 0.3.0 or later.

The Docker and Fly.io steps below use the default `path` mode. Use it only where request paths stay private.

1. Create a WHOOP app as above, with redirect URL `https://YOUR-HOST/auth/callback`.
2. Deploy it. [docs/hosted-docker.md](docs/hosted-docker.md) runs the published Docker image (from the first release on) behind HTTPS. Or use Fly.io (`fly.toml` included; check [Fly.io pricing](https://fly.io/pricing/) first):

   ```bash
   fly launch --no-deploy --copy-config --name whoop-mcp-yourname
   fly volumes create whoop_data --size 1 --region iad
   MCP_SECRET=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
   fly secrets set WHOOP_CLIENT_ID=... WHOOP_CLIENT_SECRET=... \
     MCP_SECRET="$MCP_SECRET" PUBLIC_URL=https://whoop-mcp-yourname.fly.dev
   fly deploy --ha=false
   ```

3. Open `https://YOUR-HOST/auth`, enter your `MCP_SECRET`, and approve WHOOP.
4. In claude.ai: Customize, Connectors, **Add**, **Add custom connector**, and paste `https://YOUR-HOST/<MCP_SECRET>/mcp`. The server must be reachable over HTTPS on port 443. See [docs/clients/claude-ai.md](docs/clients/claude-ai.md).

Treat that full URL as a password: anyone holding it can read the linked account's data. Keep it out of logs, screenshots and issues, and rotate `MCP_SECRET` if it leaks. For testing hosted mode from a laptop, `start.sh` runs it behind a cloudflared tunnel.

## Commands

| Command | Does |
|---|---|
| `whoop-mcp` | Runs the MCP server over stdio (what your client launches) |
| `whoop-mcp demo` | Runs the same server on built-in sample data, with no WHOOP account |
| `whoop-mcp auth` | One-time WHOOP sign-in. `--reset` asks for new app credentials, `--no-browser` prints the link without opening a browser, `--redirect-uri` uses another localhost redirect URL |
| `whoop-mcp doctor` | Checks credentials, tokens and one live API call. Add `--json` for the result as JSON on stdout |
| `whoop-mcp config` | Prints setup snippets for Codex, Claude and Cursor |
| `whoop-mcp add CLIENT` | Adds the server to Claude Desktop's, Cursor's or VS Code's config file, or prints Codex's and Claude Code's own command ([details](docs/clients/README.md#one-command)). New in 0.2.1 |
| `whoop-mcp logout` | Deletes tokens. `--all` also deletes saved credentials |
| `whoop-mcp hosted` | Runs hosted mode from environment variables |

## Troubleshooting

Start with `whoop-mcp doctor`. The common cases:

- **"No refresh token"**: run `whoop-mcp auth` once.
- **WHOOP says the redirect URL is invalid**: it must match exactly, including the port: `http://localhost:8765/callback`. Use `--redirect-uri` or `WHOOP_REDIRECT_URI` if you registered a different one.
- **"Refresh failed: 400"**: the stored refresh token went stale. Run `whoop-mcp auth` again.
- **Port 8765 is busy**: register another localhost port in your WHOOP app and pass it with `--redirect-uri`.
- **An error that doesn't say enough**: set `WHOOP_MCP_LOG=debug` in the server's environment, restart it, and read the diagnostic logs on stderr. They leave out tokens, secrets and your WHOOP records ([how](docs/troubleshooting.md#turn-on-debug-logs)).

Every message whoop-mcp shows, with its cause and fix, is in [docs/troubleshooting.md](docs/troubleshooting.md). Common questions are in [docs/faq.md](docs/faq.md).

## Development

```bash
git clone https://github.com/workblock100/whoop-mcp.git
cd whoop-mcp
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The tests use synthetic data and a mocked WHOOP API, including a full stdio launch, so you don't need a WHOOP account to contribute. `python -m whoop_mcp demo` starts the server on sample data for trying a change in a client. See [CONTRIBUTING.md](CONTRIBUTING.md) for the checks CI runs, and [docs/architecture.md](docs/architecture.md) for how the code fits together.

## License and trademarks

[MIT](LICENSE). This is an independent project, not affiliated with or endorsed by WHOOP, Inc. WHOOP is a trademark of WHOOP, Inc. Your use of the WHOOP API through your own developer app is subject to WHOOP's API terms.

Maintained by [@workblock100](https://github.com/workblock100).
