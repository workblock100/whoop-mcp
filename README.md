# WHOOP MCP

A self-hosted, read-only [Model Context Protocol](https://modelcontextprotocol.io/) server for your personal WHOOP data. It connects one WHOOP account to Claude or another Streamable HTTP MCP client. Ask about sleep, recovery, HRV, workout strain, and physiological cycles using data from the [WHOOP v2 API](https://developer.whoop.com/api/).

Each deployment uses your own WHOOP developer app and keeps OAuth tokens on the server. MCP tool results are sent to your connected client.

## Try it without a WHOOP account

Run the smoke tests on Python 3.12. They use synthetic data, exercise the MCP endpoint, and avoid external API calls.

```bash
git clone https://github.com/workblock100/whoop-mcp.git
cd whoop-mcp
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The mocked recovery query returns a synthetic record such as `{"cycle_id": 123, "score": {"recovery_score": 81, "hrv_rmssd_milli": 52}}`.

## Tools

| Tool | What it returns |
|---|---|
| `get_profile` | name, email, user id |
| `get_body_measurements` | height, weight, max HR |
| `get_today` | today's cycle (strain so far) + latest recovery + last sleep |
| `get_recent_recovery(days, limit)` | recovery score, HRV, RHR, SpO2, skin temp |
| `get_recent_sleep(days, limit)` | stages, performance %, efficiency, respiratory rate |
| `get_recent_workouts(days, limit)` | sport, strain, HR, distance, zones |
| `get_recent_cycles(days, limit)` | physiological cycles with strain |
| `get_recovery_for_cycle(cycle_id)` | recovery for one cycle |
| `get_workout(workout_id)`, `get_sleep(sleep_id)`, `get_cycle(cycle_id)` | single record by id |

## How auth works

Two layers:

1. **WHOOP ↔ server** uses OAuth 2.0. The instance owner opens `/auth`, enters the configured `MCP_SECRET`, and signs in to WHOOP. The server stores the refresh token and persists its replacements across restarts.
2. **MCP client ↔ server** uses a private URL containing `MCP_SECRET`. Treat the entire URL as a password. Anyone holding it can retrieve the linked account's data.

## Setup

### 1. Register a Whoop developer app

1. Go to <https://developer.whoop.com> → create an app
2. Save **Client ID** and **Client Secret**
3. Use your planned HTTPS URL followed by `/auth/callback` as the redirect URL. You can update it in the developer dashboard if the hostname changes.

### 2. Pick a deploy target

This example uses Fly.io and a persistent volume. Check [Fly.io pricing](https://fly.io/pricing/) before provisioning.

```bash
brew install flyctl
fly auth login
cd whoop-mcp
```

Edit `fly.toml` → change `app = "whoop-mcp-yourname"` to something unique.

```bash
fly launch --no-deploy --copy-config --name whoop-mcp-yourname
fly volumes create whoop_data --size 1 --region iad
```

### 3. Generate your MCP secret + set fly secrets

```bash
MCP_SECRET=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
fly secrets set \
  WHOOP_CLIENT_ID=YOUR_CLIENT_ID \
  WHOOP_CLIENT_SECRET=YOUR_CLIENT_SECRET \
  MCP_SECRET="$MCP_SECRET" \
  PUBLIC_URL=https://whoop-mcp-yourname.fly.dev
```

### 4. Deploy

```bash
fly deploy --ha=false
```

Once deployed, your URL is `https://whoop-mcp-yourname.fly.dev`.

### 5. Set the redirect URL in Whoop developer portal

Back at <https://developer.whoop.com>, set the **Redirect URL** for your app to:

```
https://whoop-mcp-yourname.fly.dev/auth/callback
```

### 6. Authorize Whoop (do this on your phone if you want)

Open `https://whoop-mcp-yourname.fly.dev/auth` in your browser. Enter your `MCP_SECRET`, choose **Connect WHOOP**, and approve access in WHOOP.

### 7. Add as a Claude custom connector

In Claude (web or mobile): Settings → Connectors → **Add custom connector**. Paste:

```
https://whoop-mcp-yourname.fly.dev/<MCP_SECRET>/mcp
```

Replace `<MCP_SECRET>` with the value you generated.

Try *“Summarize my recovery and resting heart rate over the last week”* or *“Show my sleep stages for the last three nights.”*

## Local dev

```bash
cp .env.example .env
# fill in WHOOP_CLIENT_ID, WHOOP_CLIENT_SECRET, MCP_SECRET, PUBLIC_URL
python server.py
```

For local OAuth testing, use a tunnel (cloudflared, ngrok) so Whoop can redirect back to you, and set `PUBLIC_URL` and the Whoop redirect URL to the tunnel URL.

## Troubleshooting

- **WHOOP authorization fails** — verify that the WHOOP redirect URL is exactly `PUBLIC_URL + /auth/callback`. Restart the flow at `/auth` if it expires.
- **Tools fail with "No refresh token"** — visit `/auth` once to complete the OAuth flow.
- **Tools fail with `Refresh failed: 400`** — the rotated refresh token in `tokens.json` got stale (e.g., volume not mounted, or you re-deployed without persistence). Visit `/auth` again to re-authorize.
- **fly.io app sleeps** — it auto-stops to save resources. First request after sleep takes a few seconds to wake.

## Security notes

- Use HTTPS and keep the full connector URL out of shared logs, screenshots, and issue reports. Rotate `MCP_SECRET` and update your client if the URL was exposed. Rotate it when upgrading an installation that ran an earlier revision.
- `tokens.json` holds live WHOOP credentials. Keep it on a private persistent volume and out of source control.
- Run one server process and one WHOOP account per deployment. The in-progress OAuth state and the MCP session live in the server process.

## Contributing

Open an [issue](https://github.com/workblock100/whoop-mcp/issues) with your MCP client, Python version, and expected behavior. Omit connector URLs, OAuth credentials, and personal records. For pull requests, run the smoke tests above and use mocked WHOOP data.

## License

[MIT](LICENSE). WHOOP is a third-party service and your use of its API is subject to WHOOP's terms.

---

## 💼 Hire the author
Built by **workblock100** — I build custom MCP servers, Python automations, web scrapers, and AI chatbots. Fixed-price from $85, working sample before you pay.
- **Upwork:** https://www.upwork.com/freelancers/~01818ac5bd67ef7935

**🛒 Ready-made products:** [MCP Server Starter Kit](https://workblocker.gumroad.com/l/qoqdkt) · [MCP Pro Pack](https://workblocker.gumroad.com/l/zteud) · [all 6 →](https://workblocker.gumroad.com)
