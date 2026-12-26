# Run WHOOP MCP on Render

Use one Render web service for one WHOOP account. This guide builds from the repository's
`Dockerfile` on `main`. The bearer option used here requires version 0.3.0 or later.
For a local client, the [local installation](install.md) needs no hosting.

Before starting, check [Render pricing](https://render.com/pricing) and confirm that your
service supports a [persistent disk](https://render.com/docs/disks). Use a private workspace.
Anyone who can inspect the service's environment or disk could access the linked account.

## 1. Create the WHOOP app

Open the [WHOOP Developer Dashboard](https://developer-dashboard.whoop.com/) and create an app.
Select all six read scopes for profile, body measurement, cycles, recovery, sleep and workout.
Select `offline` too if offered. This lets the server refresh tokens during future sessions.

The final redirect URL must be `https://YOUR-HOST/auth/callback`. If Render hasn't assigned
your hostname yet, use `http://localhost:8765/callback` temporarily and replace it in step 3
before signing in. Save the Client ID and Client Secret privately.

Generate a separate connector key with at least 24 characters and save it in a password manager.

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

## 2. Configure the web service

In the [Render dashboard](https://dashboard.render.com/), choose **New → Web Service**.
Connect your fork or choose **Public Git Repository** and enter
`https://github.com/workblock100/whoop-mcp`. Choose branch `main`, the **Docker** runtime
and the repository root. Leave the Docker command empty. The image starts `python server.py`.

Under **Advanced**, add a persistent disk mounted at **`/data`** and set the health check
path to **`/health`**. Keep a single instance. The image stores tokens in `/data/tokens.json`
and replaces the file on refresh. Mount the whole directory so the replacement and lock
file stay together. Losing the newest token can force another WHOOP sign-in.

Set these in Render's environment settings. Keep them out of Git and build commands.

| Variable | Value |
|---|---|
| `WHOOP_CLIENT_ID` | Client ID from the WHOOP app |
| `WHOOP_CLIENT_SECRET` | Client Secret from that app |
| `MCP_SECRET` | The separate random connector key |
| `MCP_AUTH_MODE` | `bearer` |
| `PUBLIC_URL` | Your exact public HTTPS origin without a trailing slash. If still unknown, use `https://pending.invalid` only for the first health check. |

Render supplies `PORT`. The server listens on `0.0.0.0` and uses that value automatically.
Leave `TOKEN_STORE_PATH` unset to keep the image's default. Review the service and disk
charges before creating it.

## 3. Check the address and sign in

1. Copy the assigned HTTPS origin from your Render service. Set `PUBLIC_URL` to that origin,
   save and redeploy if it changed. Use only a hostname you control.
2. In the WHOOP app, set the redirect to that exact origin followed by `/auth/callback`.
   Remove any temporary redirect you no longer use.
3. Open `https://YOUR-HOST/health`. Expect `{"ok":true}`. This checks the server only.
4. Open `https://YOUR-HOST/auth`. Enter `MCP_SECRET` and approve the read permissions on
   WHOOP's page. Wait for **Connected** in the same browser.

## 4. Connect Claude

Use a personal connector. Anyone sharing an API key connector can read the linked data.
In Claude's [Connectors](https://claude.ai/customize/connectors), choose **+ Add → Add custom
connector** and enter **`https://YOUR-HOST/mcp`** over HTTPS on port 443. Select **API key**,
paste just `MCP_SECRET` and choose **Authorization: Bearer**. Claude adds the prefix.
Keep WHOOP's Client Secret and OAuth tokens out of Claude.

Enable the connector in a chat. Ask “List the WHOOP tools without fetching my records.”
To check the account connection, ask for a weekly summary only if you want to share those
results with Claude. After a restart, the same request should work without signing in again.

## If something goes wrong

- **401 on `/mcp`** — check the API key and send method. **404 on `/mcp`** — check that
  the deployed source supports `MCP_AUTH_MODE=bearer` and the setting took effect.
- **Sign-in needed after redeploy** — confirm the disk is mounted at `/data` and the token
  file is inside it. Then reconnect at `/auth`. WHOOP rotates the refresh token each time.
- **Exposed key** — replace `MCP_SECRET`, redeploy and update the connector key. Use a fresh
  key when moving from a secret URL. [Render request logs](https://render.com/docs/logging)
  can include paths. Never put the key in a URL on Render. Keep authorization headers, callback
  URLs, secrets and health records out of screenshots, issue reports and exported logs.

See [Render web services](https://render.com/docs/web-services), [Docker settings](https://render.com/docs/docker),
[WHOOP OAuth](https://developer.whoop.com/docs/developing/oauth/) and
[Claude's connector guide](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp).
