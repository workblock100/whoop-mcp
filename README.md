# WHOOP MCP

[![Tests](https://github.com/workblock100/whoop-mcp/actions/workflows/tests.yml/badge.svg)](https://github.com/workblock100/whoop-mcp/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)

A read-only [Model Context Protocol](https://modelcontextprotocol.io/) server for your own WHOOP data. Ask Codex, Claude, Cursor or any MCP client about your recovery, HRV, sleep, strain and workouts, using the official [WHOOP v2 API](https://developer.whoop.com/api/).

- **Runs on your machine.** No server to rent, no tunnel. One sign-in, then your MCP client starts it as needed.
- **Read-only.** It requests read scopes only and has no tool that changes anything.
- **Stores no health data.** It keeps your OAuth tokens on disk and nothing else. No telemetry, no third-party calls besides WHOOP.
- **Trends in one call.** `get_trends` pages through up to 90 days and returns averages, ranges and which way each metric is moving.

<!-- mcp-name: io.github.workblock100/whoop-mcp -->

## What you can ask

- "How has my HRV moved over the last 30 days, and is my resting heart rate trending down?"
- "Compare my sleep on nights after a high-strain day with the rest of the month."
- "How many green, yellow and red recovery days did I have in the last 30 days?"
- "What did today look like so far: strain, recovery, last night's sleep?"
- "On nights after my hardest days, do I sleep less and wake up with lower recovery and HRV?"
- "Give me a week-by-week table of my recovery, sleep and strain for the last two months."

More [example questions](docs/example-questions.md), grouped by theme, with the tool that answers each.

## Quickstart (about 5 minutes)

You need Python 3.11+ and [uv](https://docs.astral.sh/uv/) (or pipx).

### 1. Create your WHOOP developer app

Each user brings their own app, so no WHOOP credentials ever live in this repo.

1. Sign in at <https://developer.whoop.com> and create an app.
2. Add the redirect URL `http://localhost:8765/callback`.
3. Tick the read scopes: profile, body measurement, cycles, recovery, sleep, workout.
4. Keep the Client ID and Client Secret handy.

New apps start in WHOOP's Sandbox tier, which allows up to 10 members. A personal app only ever has one: you.

### 2. Connect your account (one time)

```bash
uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp auth
```

Paste the Client ID and Secret when asked. Your browser opens WHOOP's consent page, and once you approve, the tokens are saved to your config folder (`~/.config/whoop-mcp` on macOS and Linux, readable only by you; `%APPDATA%\whoop-mcp` on Windows, inside your user profile).

Prefer pipx? `pipx install git+https://github.com/workblock100/whoop-mcp`, then run `whoop-mcp auth`.

### 3. Add it to your MCP client

Client guides: step-by-step setup for Codex, Claude Code, Claude Desktop, Cursor, VS Code and claude.ai is in [docs/clients/](docs/clients/). VS Code uses a different format from the snippets below.

One-click options: a [Claude Desktop extension](docs/clients/claude-desktop.md#one-click-install) and install links for [Cursor](docs/clients/cursor.md#one-click-install) and [VS Code](docs/clients/vscode.md#one-click-install).

**Codex CLI**

```bash
codex mcp add whoop -- uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp
```

or in `~/.codex/config.toml`:

```toml
[mcp_servers.whoop]
command = "uvx"
args = ["--from", "git+https://github.com/workblock100/whoop-mcp", "whoop-mcp"]
```

**Claude Code**

```bash
claude mcp add whoop -- uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp
```

**Claude Desktop** (`claude_desktop_config.json`) and **Cursor** (`~/.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "whoop": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/workblock100/whoop-mcp", "whoop-mcp"]
    }
  }
}
```

`whoop-mcp config` prints all of these. `whoop-mcp doctor` checks that everything is connected.

## Tools

| Tool | What it returns |
|---|---|
| `get_today` | Today's cycle (strain so far), latest recovery, last sleep |
| `get_trends(days)` | Averages, min/max and direction for recovery, HRV, resting HR, sleep, strain and workouts over up to 90 days |
| `get_weekly_summary(weeks)` | One row per ISO week (Monday start, UTC), oldest first: average recovery, HRV, resting HR, hours asleep, sleep performance, average and total day strain, workout count, for up to 26 weeks |
| `get_strain_vs_next_night(days)` | Next-night sleep and next-morning recovery and HRV after your high-strain days (top third) compared with your other days, over up to 90 days. A correlation, not a cause |
| `get_sleep_debt(nights)` | WHOOP's sleep need against hours asleep for each of the last nights (up to 90): hours short per night, averages, total hours short, nights that met the need, and the newest need split into baseline, sleep debt, recent strain and naps |
| `get_baseline_check(baseline_days)` | The latest recovery score, HRV, resting HR, SpO2 and skin temp compared with your own previous 7 to 90 days: average, usual range (average ± 1.5 SD) and whether each is above, below or within it. A comparison with your own history, not a medical alert |
| `get_sleep_timing(nights)` | How regular your sleep start and wake times are, in local clock time: average, spread in minutes, earliest and latest, over 5 to 90 nights |
| `get_recent_recovery(days, limit, next_token)` | Recovery score, HRV, resting HR, SpO2, skin temp |
| `get_recent_sleep(days, limit, next_token)` | Sleep stages, performance, efficiency, consistency, respiratory rate |
| `get_recent_workouts(days, limit, next_token)` | Sport, strain, heart rate, distance, HR zones |
| `get_recent_cycles(days, limit, next_token)` | Physiological cycles with strain |
| `get_recovery_for_cycle(cycle_id)` | Recovery for one cycle |
| `get_workout`, `get_sleep`, `get_cycle` | One record by id |
| `get_profile`, `get_body_measurements` | Name and email; height, weight, max HR |

List tools return one page of up to 25 records plus a `next_token` for the next page. Every tool is marked read-only for clients that show tool annotations.

## Privacy and security

- **Where your data goes:** WHOOP's API, to this process on your machine, to the MCP client you connected. Your client's own data policy then applies, so check its settings, for example whether chats can be used for model training.
- **What is stored:** your WHOOP OAuth tokens and, if you let `auth` save them, your app's Client ID and Secret. Both are written with owner-only permissions on macOS and Linux. On Windows they sit in your user profile folder with that folder's normal permissions. No health data is cached or written to disk.
- **Scopes:** read-only scopes plus `offline` (needed to refresh tokens). There are no write tools.
- **Remove everything:** `whoop-mcp logout --all`, then revoke the app's access in WHOOP if you like.
- **Not medical advice.** This tool returns your data. It does not diagnose or advise.

See [SECURITY.md](SECURITY.md) to report a vulnerability.

## Hosted mode (claude.ai web and mobile)

claude.ai's web and mobile apps can't launch local programs, so they need an HTTPS server. Hosted mode runs one server for one WHOOP account behind a secret URL.

1. Create a WHOOP app as above, with redirect URL `https://YOUR-HOST/auth/callback`.
2. Deploy with Docker anywhere, or Fly.io (`fly.toml` included; check [Fly.io pricing](https://fly.io/pricing/) first):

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
| `whoop-mcp auth` | One-time WHOOP sign-in. `--reset` asks for new app credentials |
| `whoop-mcp doctor` | Checks credentials, tokens and one live API call |
| `whoop-mcp config` | Prints setup snippets for Codex, Claude and Cursor |
| `whoop-mcp logout` | Deletes tokens. `--all` also deletes saved credentials |
| `whoop-mcp hosted` | Runs hosted mode from environment variables |

## Troubleshooting

- **"No refresh token"**: run `whoop-mcp auth` once.
- **WHOOP says the redirect URL is invalid**: it must match exactly, including the port: `http://localhost:8765/callback`. Use `--redirect-uri` or `WHOOP_REDIRECT_URI` if you registered a different one.
- **"Refresh failed: 400"**: the stored refresh token went stale. Run `whoop-mcp auth` again.
- **Port 8765 is busy**: register another localhost port in your WHOOP app and pass it with `--redirect-uri`.

## Development

```bash
git clone https://github.com/workblock100/whoop-mcp.git
cd whoop-mcp
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The tests use synthetic data and a mocked WHOOP API, including a full stdio launch, so you don't need a WHOOP account to contribute. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License and trademarks

[MIT](LICENSE). This is an independent project, not affiliated with or endorsed by WHOOP, Inc. WHOOP is a trademark of WHOOP, Inc. Your use of the WHOOP API through your own developer app is subject to WHOOP's API terms.

Maintained by [@workblock100](https://github.com/workblock100).
