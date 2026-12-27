# Troubleshooting

Each entry gives the symptom, the cause and the fix. Messages in quotes or in text blocks are the exact text whoop-mcp shows, unless the entry names another source. Parts in `<angle brackets>` change from case to case.

Commands below are written as `whoop-mcp <command>`. If you use uvx, as in the Quickstart, run the full form:

```bash
uvx mcp-whoop doctor
```

If you installed with pipx, `whoop-mcp doctor` works as written.

Start with `whoop-mcp doctor`. It checks your credentials, your tokens and one live WHOOP call, and it prints no secrets, so its output is safe to share in an issue.

- [Reading `whoop-mcp doctor`](#reading-whoop-mcp-doctor)
- [Setting up the WHOOP developer app](#setting-up-the-whoop-developer-app)
- [Signing in with `whoop-mcp auth`](#signing-in-with-whoop-mcp-auth)
- [Errors from tools in your client](#errors-from-tools-in-your-client)
- [Installing and starting: uv, uvx, git](#installing-and-starting-uv-uvx-git)
- [Your client doesn't show the tools](#your-client-doesnt-show-the-tools)
- [Windows](#windows)
- [Hosted mode and claude.ai custom connectors](#hosted-mode-and-claudeai-custom-connectors)
- [Turn on debug logs](#turn-on-debug-logs)
- [Still stuck](#still-stuck)

## Reading `whoop-mcp doctor`

When everything works, `doctor` prints this and exits with status 0:

```text
whoop-mcp 0.2.0
Config folder: /Users/you/.config/whoop-mcp
Credentials:   found
Tokens:        found
WHOOP API:     OK, read-only access works
```

| Line | What it says | What it means |
|---|---|---|
| `Config folder:` | a path | Where whoop-mcp looks for `credentials.json` and `tokens.json`. See [Doctor works in a terminal, but the client says WHOOP isn't connected](#doctor-works-in-a-terminal-but-the-client-says-whoop-isnt-connected). |
| `Credentials:` | `missing (run whoop-mcp auth)` | No Client ID and Secret in `WHOOP_CLIENT_ID` and `WHOOP_CLIENT_SECRET`, and none saved in `credentials.json`. Run `whoop-mcp auth`. |
| `Tokens:` | `missing (run whoop-mcp auth)` | No `tokens.json` in the config folder (or at `TOKEN_STORE_PATH`, if you set it). Run `whoop-mcp auth`. |
| `WHOOP API:` | `failed (No refresh token. ...)` | See [No refresh token](#no-refresh-token). |
| `WHOOP API:` | `failed (Refresh failed: <status> <WHOOP's reply>. ...)` | See [Refresh failed](#refresh-failed). |
| `WHOOP API:` | `failed (WHOOP API <status> on /developer/v2/user/measurement/body: <WHOOP's reply>)` | WHOOP answered but refused the call. `401` means WHOOP rejected the token even after a refresh: run `whoop-mcp auth` again. If a `Scopes:` line follows, that is the reason. |
| `WHOOP API:` | `failed (WHOOP rate limit reached (429) on <path>. Try again in a minute.)` | Wait before retrying. See [rate limits](#whoop-api-429) for the 0.2.1 message. |
| `WHOOP API:` | `failed (could not reach WHOOP (<error type>). Check that this computer is online and that any proxy or firewall lets it reach api.prod.whoop.com)` | No answer from WHOOP at all: no network, a proxy or firewall in the way, or WHOOP down. |
| `Sign-in:` | the message `auth` would stop with | Shown only while there are no tokens, when `auth` couldn't listen for WHOOP's reply right now: see [Port 8765 is already in use](#port-8765-is-already-in-use), or the redirect URI entry under [Signing in](#signing-in-with-whoop-mcp-auth). |
| `Scopes:` | `WHOOP didn't grant <scopes>, ...` | Your saved sign-in lacks some of the data whoop-mcp reads. See [Warnings after "Connected."](#warnings-after-connected). |
| `Refresh token:` | `WHOOP issued no refresh token, ...` | Access stops within about an hour. See [Warnings after "Connected."](#warnings-after-connected). |

If either `Credentials` or `Tokens` is missing, `doctor` stops there and doesn't call WHOOP. `doctor` exits with status 1 whenever it prints a problem, `Scopes:` and `Refresh token:` included.

### Doctor works in a terminal, but the client says WHOOP isn't connected

**Symptom:** `doctor` in your terminal is all OK, but tools in your client fail with [No refresh token](#no-refresh-token), or the client's log shows "whoop-mcp: no WHOOP credentials found. Run `whoop-mcp auth` in a terminal to connect WHOOP."

**Cause:** your client starts whoop-mcp with its own environment, which can differ from your terminal's. whoop-mcp picks its config folder in this order:

1. `WHOOP_MCP_HOME`, if set.
2. Windows: `%APPDATA%\whoop-mcp`.
3. Elsewhere: `$XDG_CONFIG_HOME/whoop-mcp`, else `~/.config/whoop-mcp` (macOS included).

If your terminal and client use different settings, they may look in different config folders. If only your terminal has `WHOOP_CLIENT_ID` and `WHOOP_CLIENT_SECRET`, see [Credentials set as environment variables weren't saved](#credentials-set-as-environment-variables-werent-saved).

**Fix:** tell the client where the folder is. Copy the `Config folder:` path that `doctor` prints and add it as `WHOOP_MCP_HOME` in the server's environment settings.

Claude Desktop, Cursor and other clients that use `mcpServers` JSON (keep any extra field your client's guide shows, such as Cursor's `"type": "stdio"`):

```json
{
  "mcpServers": {
    "whoop": {
      "command": "uvx",
      "args": ["mcp-whoop"],
      "env": { "WHOOP_MCP_HOME": "/Users/you/.config/whoop-mcp" }
    }
  }
}
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.whoop]
command = "uvx"
args = ["mcp-whoop"]
env = { WHOOP_MCP_HOME = "/Users/you/.config/whoop-mcp" }
```

Restart the client afterwards. Other clients have a similar setting; check their docs.

## Setting up the WHOOP developer app

These steps follow WHOOP's developer docs (links at the bottom of this section).

- **Where:** sign in to the WHOOP Developer Dashboard at <https://developer-dashboard.whoop.com> with your WHOOP account. The dashboard asks you to create a Team before your first app.
- **Limit:** you can create up to 5 apps.
- **Redirect URL:** each app needs at least one, and WHOOP says "The redirect URI on your OAuth authorization request must match the value in the Developer Dashboard." For local mode, add exactly `http://localhost:8765/callback`. You can add more than one, for example a hosted-mode URL as well.
- **Scopes:** tick all six read scopes: profile, body measurement, cycles, recovery, sleep, workout. whoop-mcp asks for every one of them (`read:profile`, `read:body_measurement`, `read:cycles`, `read:sleep`, `read:recovery`, `read:workout`) plus `offline`, which WHOOP requires before it issues a refresh token.
- **Client ID and Secret:** shown after you create the app. You can see them again later by opening the app from the Apps section.
- **Editing:** open the app and click the pencil icon. Changes to the redirect URL or scopes apply the next time you run `whoop-mcp auth`.
- **Member limit:** new apps start on WHOOP's Sandbox tier, which allows up to 10 WHOOP members and needs no request. A personal app only ever has you.

Sources: <https://developer.whoop.com/docs/developing/getting-started>, <https://developer.whoop.com/docs/developing/oauth>, <https://developer.whoop.com/api/> (scopes), <https://developer.whoop.com/docs/developing/app-approval> (checked Dec 2026).

## Signing in with `whoop-mcp auth`

`auth` asks for your Client ID and Secret (unless it already has them), prints the redirect URL it uses, opens WHOOP's consent page and waits up to 5 minutes on a local listener for WHOOP to send your browser back.

Before it asks for the Client ID and Secret, `auth` says what your WHOOP app needs. With the default redirect URL:

```text
No WHOOP app yet? Create one in the WHOOP Developer Dashboard: https://developer-dashboard.whoop.com
Your WHOOP app's Redirect URL must be exactly: http://localhost:8765/callback
Tick these scopes: read:profile, read:body_measurement, read:cycles, read:sleep, read:recovery, read:workout, plus offline if the list offers it, so you stay signed in.
Then paste the app's Client ID and Client Secret.
```

When it doesn't ask, because it has saved credentials or both `WHOOP_CLIENT_ID` and `WHOOP_CLIENT_SECRET` are set, it prints only the Redirect URL line.

The Client Secret prompt is hidden: nothing appears as you type or paste. That's expected.

When sign-in fails, `auth` prints `Not connected:`, then what went wrong and the fix. The messages below are shown as `auth` prints them for the default redirect URL, `http://localhost:8765/callback`. With `WHOOP_CLIENT_ID` or `WHOOP_CLIENT_SECRET` set, the step "run `whoop-mcp auth --reset` and paste both again" reads "correct WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET where you set them (auth reads them from your environment), then run `whoop-mcp auth --reset`" instead, because `auth` takes the values from those variables whenever they are set, even with `--reset`.

WHOOP's developer docs don't list the errors its sign-in can return. The error codes below are the standard OAuth 2.0 ones ([RFC 6749, sections 4.1.2.1 and 5.2](https://www.rfc-editor.org/rfc/rfc6749#section-4.1.2.1)), and `auth` shows the code in brackets.

### WHOOP shows an error page, or `auth` times out

```text
Not connected: Timed out before WHOOP sent your browser back to http://localhost:8765/callback. If WHOOP showed an error page instead of asking you to approve, set a Redirect URL of exactly http://localhost:8765/callback on your app at https://developer-dashboard.whoop.com, then run `whoop-mcp auth` again. If that URL is already there, the Client ID is wrong: run `whoop-mcp auth --reset` and paste both again.
```

If you press Ctrl+C while `auth` waits, the same message starts with "Stopped" instead of "Timed out". `auth` says so on the line "Waiting for WHOOP (5 minutes). If WHOOP shows an error page instead of asking you to approve, press Ctrl+C to see what to fix."

**Cause:** your browser never came back to the local listener. WHOOP says "The redirect URI on your OAuth authorization request must match the value in the Developer Dashboard", and OAuth 2.0 doesn't send the browser back for a redirect URL the app hasn't registered or for an unknown Client ID, so WHOOP shows an error page instead. `auth` prints the URL it uses on the line "Your WHOOP app's Redirect URL must be exactly: `<url>`". Other causes: not finishing within 5 minutes, or a browser on another computer (see [No browser opens](#no-browser-opens-ssh-a-server-or-a-container)).

**Fix:**

1. In the Developer Dashboard, open your app and check its redirect URLs. One must be exactly `http://localhost:8765/callback`: `http`, not `https`; `localhost`; port `8765`; path `/callback`; no trailing slash.
2. If you registered a different local URL, such as `http://127.0.0.1:8765/callback`, pass it: `whoop-mcp auth --redirect-uri http://127.0.0.1:8765/callback`, or set `WHOOP_REDIRECT_URI`.
3. If the redirect URL is right, the Client ID is wrong: run `whoop-mcp auth --reset` to enter both values again.

### "Not connected: Timed out: `<n>` request(s) reached `<url>` but did not match this sign-in, ..."

```text
Not connected: Timed out: 1 request(s) reached http://localhost:8765/callback but did not match this sign-in, probably from an old WHOOP tab or an earlier `whoop-mcp auth`. Close old WHOOP tabs, then run `whoop-mcp auth` again and open only the link it prints.
```

**Cause:** a reply reached the listener, but it carried the security code (OAuth `state`) of a different sign-in, for example from an old WHOOP tab or an earlier `auth` run. `auth` ignores such replies and keeps waiting for its own.

**Fix:** close any old WHOOP consent tabs, run `whoop-mcp auth` once and open the link it prints.

### No browser opens (SSH, a server or a container)

When `auth` can't open a browser, or you pass `--no-browser`, it prints:

```text
No browser opened here: copy the link above into a browser on this computer.
```

Over SSH it prints this instead:

```text
No browser opened here, and you're connected over SSH: a browser on your own computer would send WHOOP's reply to its own localhost, not to this one. On your computer, run `ssh -L 8765:localhost:8765 <this host>` in another terminal and keep it open, then open the link there.
```

**Cause:** WHOOP sends your browser back to `localhost`, which is always the computer the browser runs on. A browser on your laptop can't reach a listener on a server you're signed in to, so the sign-in [times out](#whoop-shows-an-error-page-or-auth-times-out).

**Fix:** open the link in a browser on the same computer as `auth`. Over SSH, forward the port first as the message says, with your usual SSH host in place of `<this host>`, then open the link in your own browser.

### WHOOP sent an error back instead of a code

WHOOP sends your browser back with an error code when it can't grant access. Each code gets its own message.

`access_denied`:

```text
Not connected: You didn't approve access on WHOOP's page (access_denied). Run `whoop-mcp auth` again and approve.
```

`invalid_scope`, when your app doesn't allow every scope whoop-mcp asks for:

```text
Not connected: Your WHOOP app doesn't allow all the data whoop-mcp reads (invalid_scope). In your app at https://developer-dashboard.whoop.com, tick all six read scopes (profile, body measurement, cycles, recovery, sleep, workout), save it, then run `whoop-mcp auth` again.
```

If your app's scope list also offers `offline`, tick it too: WHOOP issues a refresh token only with it.

`server_error` or `temporarily_unavailable`:

```text
Not connected: WHOOP had a problem on its side (server_error). Wait a few minutes, then run `whoop-mcp auth` again.
```

A reply with neither a code nor an error:

```text
Not connected: WHOOP sent your browser back without a sign-in code. Run `whoop-mcp auth` again.
```

Any other code, such as `unauthorized_client` or `invalid_request`, comes with WHOOP's own description, if it sent one: "Not connected: WHOOP did not grant access (`<code>`: `<WHOOP's description>`). Check the Client ID and the Redirect URL of your app at https://developer-dashboard.whoop.com, then run `whoop-mcp auth --reset` and paste both again."

### WHOOP refused to swap the code for tokens

You approved, but WHOOP refused to give `auth` tokens for the code.

A wrong Client ID or Client Secret, the usual reason (a stray character from pasting, or the secret of a different app):

```text
Not connected: WHOOP didn't accept your Client ID and Client Secret (invalid_client). Copy both again from your app at https://developer-dashboard.whoop.com, then run `whoop-mcp auth --reset` and paste both again.
```

A code that expired or was used already:

```text
Not connected: WHOOP didn't accept the sign-in code (invalid_grant): it expired or was already used. Run `whoop-mcp auth` again.
```

WHOOP answered `429` or a `5xx` status: "Not connected: WHOOP is busy or had a problem on its side (`<status>`). Wait a few minutes, then run `whoop-mcp auth` again."

No answer from WHOOP at all: "Not connected: Token exchange failed: could not reach WHOOP (`<error type>`). Check that this computer is online (and any proxy or firewall lets it reach api.prod.whoop.com), then run `whoop-mcp auth` again."

Anything else shows WHOOP's reply: "Not connected: Token exchange failed: `<status>` `<WHOOP's reply>`. Run `whoop-mcp auth` again; if it fails the same way, run `whoop-mcp auth --reset` and paste both again."

### Warnings after "Connected."

`auth` checks what WHOOP granted. It still saves the tokens, and `whoop-mcp doctor` repeats each warning on a `Scopes:` or `Refresh token:` line until you sign in again.

Some read scopes missing (here `read:workout`):

```text
Warning: WHOOP didn't grant read:workout, so tools that read that data fail. In your app at https://developer-dashboard.whoop.com, tick all six read scopes (profile, body measurement, cycles, recovery, sleep, workout), save it, then run `whoop-mcp auth` again.
```

No refresh token:

```text
Warning: WHOOP issued no refresh token, so access stops when this sign-in expires, within about an hour. If your app's scope list offers offline, tick it, then run `whoop-mcp auth` again.
```

WHOOP's docs say "You must request the offline scope to receive a refresh token". whoop-mcp always asks for it, so a missing refresh token means WHOOP didn't grant it.

### "Not connected: Local sign-in needs a redirect URI like http://localhost:8765/callback (got '`<url>`')."

**Cause:** `--redirect-uri` or `WHOOP_REDIRECT_URI` is set to something the local listener can't serve. It must be `http` on `localhost` or `127.0.0.1`. An `https://YOUR-HOST/auth/callback` URL belongs to [hosted mode](#hosted-mode-and-claudeai-custom-connectors).

**Fix:** pass a local URL that is also registered on your app, or unset `WHOOP_REDIRECT_URI` to use the default.

### Port 8765 is already in use

**Symptom:** `auth` stops before it opens the browser, with this message (the part after the port number is your system's own wording; this is Linux's):

```text
Not connected: Could not listen on port 8765: Address already in use. Usually another program is using it, such as another `whoop-mcp auth` that is still waiting. Close that program, or pass --redirect-uri with another port and add that URL as a Redirect URL on your WHOOP app.
```

While you have no tokens, `whoop-mcp doctor` checks the port too and prints the same message on a `Sign-in:` line.

**Cause:** something else already listens on port 8765: often another `whoop-mcp auth` that is still waiting, or an unrelated program.

**Fix:**

1. Stop the other `auth` (Ctrl+C in its terminal), or wait up to 5 minutes for it to time out.
2. To see what holds the port: `lsof -i :8765` (macOS, Linux) or `netstat -ano | findstr :8765` (Windows).
3. Or use another port: add `http://localhost:8766/callback` as an extra redirect URL on your WHOOP app, then run `whoop-mcp auth --redirect-uri http://localhost:8766/callback`.

Only sign-in uses a port. The MCP server itself talks to your client over stdio and doesn't listen on any port.

### Credentials set as environment variables weren't saved

**Symptom:** `doctor` in your terminal says `Credentials:   found`, but the client's log says "whoop-mcp: no WHOOP credentials found. Run `whoop-mcp auth` in a terminal to connect WHOOP."

**Cause:** `doctor` can find `WHOOP_CLIENT_ID` and `WHOOP_CLIENT_SECRET` in your terminal even if your client has neither those variables nor a saved copy in its config folder.

**Fix:** Check that your terminal and client use the [same config folder](#doctor-works-in-a-terminal-but-the-client-says-whoop-isnt-connected). With both variables set in the terminal, complete sign-in with `uvx mcp-whoop auth` (or `whoop-mcp auth` with pipx). After a successful token exchange, `auth` saves the pair to `credentials.json` if the saved values are missing or different. You don't need `--reset` for this.

The Claude Desktop extension's optional Client ID and Client Secret settings may be left empty: an empty setting doesn't hide the saved file.

## Errors from tools in your client

Clients usually show a failed tool as "Error executing tool `<tool>`: `<message>`". `get_today` instead returns the message under `current_cycle_error`, `latest_recovery_error` or `last_sleep_error`.

In version 0.3.0 and later, a network failure such as `Could not reach WHOOP (ReadTimeout). Try again shortly.` affects only that section of `get_today`. You can use the other sections. Treat the missing value as unknown and retry later.

<a id="no-refresh-token"></a>

### "No refresh token. Run `whoop-mcp auth` in a terminal to connect WHOOP."

**Cause:** there's no usable refresh token in `tokens.json`. Either you never signed in, you ran `whoop-mcp logout`, or the client is [looking in a different config folder](#doctor-works-in-a-terminal-but-the-client-says-whoop-isnt-connected). If it worked for about an hour after signing in and then stopped, WHOOP didn't issue a refresh token: it only does when the `offline` scope is granted.

**Fix:** run `whoop-mcp auth`, then `whoop-mcp doctor`. If `doctor` passes but the client still fails, it's the config folder. If it keeps stopping after an hour, check your app's scopes for an `offline` option and run `auth` again.

<a id="refresh-failed"></a>

### "Refresh failed: `<status>` `<WHOOP's reply>`. Run `whoop-mcp auth` in a terminal to connect WHOOP."

**Cause:** WHOOP refused the stored refresh token. WHOOP replaces the refresh token every time it's used. Its docs say "the refresh token from the refresh response is now the valid refresh token", and a second request with the old one fails. whoop-mcp saves each new token to `tokens.json`, and every running copy re-reads that file when it changes. A refresh also holds a lock file (on Windows too), so two copies on the same computer don't refresh with the same token. Copies that can't share the lock, such as copies on two computers, can still collide, and one of them fails. Two copies means two MCP clients, two sessions of a client that starts its own copy per session (such as two Claude Code terminals), or `whoop-mcp doctor` refreshing while a client is open. It also happens if you deleted the WHOOP app or switched to another app's credentials.

**Fix:**

1. Quit the client that shows the error completely and start it again, so whoop-mcp reloads `tokens.json`. Then ask again.
2. If it still fails, or `doctor` shows `Refresh failed` too, run `whoop-mcp auth`.
3. On Windows, to avoid repeats, keep one client using WHOOP at a time.

Source for token rotation: <https://developer.whoop.com/docs/developing/oauth> (checked Dec 2026).

<a id="whoop-api-429"></a>

### "WHOOP rate limit reached (429) on `<path>`. Try again in a minute."

Version 0.2.1 reports `WHOOP API 429 on <path>` immediately. Version 0.3.0 and later retry the same page up to three times. It waits at most 30 seconds across the pages of each collection.

**Cause:** WHOOP's rate limit. By default WHOOP allows 100 requests per minute and 10,000 per day, and answers `429 - Too Many Requests` past that. Tools that cover long windows page through WHOOP 25 records at a time for several record types. For someone who wears WHOOP daily, one 90-day `get_trends` call makes about 15 requests and one 26-week `get_weekly_summary` about 30, so a few in a row can reach the per-minute limit.

**Fix:** wait a minute and ask again, or ask about a shorter window. The limits apply to your developer app, so a hosted and a local setup that share one app also share the limit. WHOOP can raise them: open your app in the Developer Dashboard, click **Open Request** and choose **Rate limit increase**.

Source: <https://developer.whoop.com/docs/developing/rate-limiting> (checked Dec 2026).

### "WHOOP API 401 on `<path>`: `<WHOOP's reply>`"

**Cause:** on a 401, whoop-mcp refreshes the access token once and retries. This error means WHOOP refused the new token too.

**Fix:** run `whoop-mcp doctor`, then `whoop-mcp auth` if it fails.

### "WHOOP API 404 on `<path>`"

**Cause:** usually from `get_workout`, `get_sleep`, `get_cycle` or `get_recovery_for_cycle` with an id WHOOP doesn't have for you. Workout and sleep ids are UUIDs, cycle ids are numbers.

**Fix:** ask for the recent list first (`get_recent_workouts`, `get_recent_sleep`, `get_recent_cycles`) and use an id from it.

### Dates look a day off

**Cause:** every tool works in UTC. `days` windows count back from now in UTC, and `get_weekly_summary` weeks start on Monday, UTC.

**Fix:** depending on your time zone, UTC is on a different date from yours for part of each day. Keep that in mind, or ask your client to convert times to your time zone.

### `get_strain_vs_next_night` returns a message instead of numbers

**Symptom:** "Not enough data to compare: each group needs at least 4 paired days, and this window has `<n>` high-strain and `<n>` lower-strain days. Try a longer window."

**Fix:** ask for a longer window, up to 90 days.

## Installing and starting: uv, uvx, git

### `uvx: command not found` (or "not recognized" on Windows)

**Cause:** uv isn't installed, or your shell can't find it yet.

**Fix:** install uv from <https://docs.astral.sh/uv/getting-started/installation/>, then open a new terminal. The standalone installer puts `uv` and `uvx` in `~/.local/bin` (Windows: `%USERPROFILE%\.local\bin`) and can add that folder to your shell's `PATH`. Homebrew, WinGet and pipx put it elsewhere; `which uvx` (macOS, Linux) or `where.exe uvx` (Windows) shows where.

If you prefer pipx: `pipx install mcp-whoop`, then use `whoop-mcp` (or its full path) as the client's `command` with no `args`.

### Your client can't find `uvx`, though your terminal can

**Cause:** apps started from the Dock, Start menu or a launcher often get a shorter `PATH` than your terminal, so they don't see `~/.local/bin` or Homebrew's folder.

**Fix:** replace `"uvx"` in the client config with the full path that `which uvx` or `where.exe uvx` prints, for example `"/Users/you/.local/bin/uvx"`. On Windows, see [Windows](#windows) for how to write the path in JSON.

### "Git executable not found. Ensure that Git is installed and available."

**Cause:** this is uv's message. Installing from source (`--from git+https://github.com/workblock100/whoop-mcp`) needs Git to fetch the code. The PyPI form, `uvx mcp-whoop`, does not.

**Fix:** use `uvx mcp-whoop`, or install Git (<https://git-scm.com/install/>) and open a new terminal.

### The first start is slow or times out

**Cause:** on first run, uv downloads and installs the package and its dependencies (and Python, if needed). Some clients stop waiting before that's done. Codex, for example, waits 30 seconds by default.

**Fix:** run the server once in a terminal so uv caches it: `uvx mcp-whoop --version` should print `whoop-mcp <version>`. Then restart the client. For Codex you can also add `startup_timeout_sec = 60` under `[mcp_servers.whoop]` ([Codex guide](clients/codex.md)).

### Running `whoop-mcp` in a terminal seems to hang

**Cause:** with no command, `whoop-mcp` is the MCP server. It waits for an MCP client on stdin. That's what your client launches.

**Fix:** press Ctrl+C. To check your setup by hand, use `whoop-mcp doctor`.

## Your client doesn't show the tools

Work through these in order:

1. **Restart the client completely.** Quit it, then open it again. In Claude Desktop, closing the window is not enough.
2. **Check the config file is valid.** A missing comma or brace in JSON, or a quoting mistake in TOML, is the usual cause. VS Code uses a different shape from the other JSON clients; see its guide.
3. **Check the scope or project.** Claude Code's default `local` scope only applies to the current project, so add it with `--scope user` to use it everywhere. Codex reads a project's `.codex/config.toml` only for trusted projects.
4. **Warm the uv cache** as in [The first start is slow](#the-first-start-is-slow-or-times-out).
5. **Read the client's log** for the server's own output. whoop-mcp writes its messages to stderr, which most clients log.
6. **Run `whoop-mcp doctor`.** If the tools appear but every call fails, the server started without credentials or tokens: see [Doctor works in a terminal, but the client says WHOOP isn't connected](#doctor-works-in-a-terminal-but-the-client-says-whoop-isnt-connected).

Where to look, per client. Each guide lists the official docs it follows, and those docs are the source for client menus, file locations and logs:

| Client | Our guide | Where to check | Official docs |
|---|---|---|---|
| Codex CLI and IDE extension | [codex.md](clients/codex.md) | `codex mcp list`; `/mcp` in the Codex TUI | <https://learn.chatgpt.com/docs/extend/mcp> |
| Claude Code | [claude-code.md](clients/claude-code.md) | `claude mcp list`, `claude mcp get whoop`; `/mcp` inside Claude Code | <https://code.claude.com/docs/en/mcp> |
| Claude Desktop | [claude-desktop.md](clients/claude-desktop.md) | Logs in `~/Library/Logs/Claude` (macOS): `mcp.log` and `mcp-server-whoop.log`. Windows locations are in the guide | <https://modelcontextprotocol.io/docs/develop/connect-local-servers>, <https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop> |
| Cursor | [cursor.md](clients/cursor.md) | The `whoop` toggle under **Customize**; Output panel, **MCP Logs** | <https://docs.grok.com/build/agents-window/mcp> (where `cursor.com/docs/mcp` now redirects) |
| VS Code | [vscode.md](clients/vscode.md) | Accept trust and startup prompts; expand a tool call in chat; the server's output | <https://code.visualstudio.com/docs/agent-customization/mcp-servers> |
| claude.ai web and mobile | [claude-ai.md](clients/claude-ai.md) | See [Hosted mode](#hosted-mode-and-claudeai-custom-connectors) | <https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp> |

## Windows

- **Config folder:** `%APPDATA%\whoop-mcp`, usually `C:\Users\you\AppData\Roaming\whoop-mcp`. It holds `credentials.json` and `tokens.json`. As on macOS and Linux, they are owner-only: whoop-mcp gives each file an access list that lets only your account and SYSTEM open it.
- **Backslashes in JSON:** write each `\` in a path as `\\`, for example `"C:\\Users\\you\\.local\\bin\\uvx.exe"`. Forward slashes also work in most Windows paths.
- **`${APPDATA}` in an error or path:** the MCP docs note that a server's logs can show an unexpanded `${APPDATA}` on Windows. If whoop-mcp gets that value, it looks for its files in the wrong place. Set `WHOOP_MCP_HOME` in the server's `env` to the full folder path, for example `"WHOOP_MCP_HOME": "C:\\Users\\you\\AppData\\Roaming\\whoop-mcp"` (see [the example above](#doctor-works-in-a-terminal-but-the-client-says-whoop-isnt-connected)).
- **WSL:** whoop-mcp run inside WSL uses the Linux folder (`~/.config/whoop-mcp`), not `%APPDATA%`. Run `whoop-mcp auth` on the same side, Windows or WSL, as the client that starts the server.
- **Claude Desktop logs:** see the [Claude Desktop guide](clients/claude-desktop.md#if-it-does-not-show-up), which lists both Windows log folders.
- **Port in use:** `auth` says "Could not listen on port 8765:" followed by Windows' own wording, which can read like a permissions problem. See [Port 8765 is already in use](#port-8765-is-already-in-use).

Source for `${APPDATA}`: <https://modelcontextprotocol.io/docs/develop/connect-local-servers> (checked Dec 2026).

## Hosted mode and claude.ai custom connectors

Hosted mode is set up in the README's [Hosted mode](../README.md#hosted-mode-claudeai-web-and-mobile) section, and the claude.ai side in the [claude.ai guide](clients/claude-ai.md).

### The server exits on start

It prints one of these messages and stops:

| Message | Fix |
|---|---|
| `WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET are required.` | Set both, for example with `fly secrets set`. |
| `MCP_AUTH_MODE must be path or bearer.` | Set exactly `bearer` or `path`. Leaving the variable unset selects `path`. |
| `MCP_SECRET must be a valid bearer token.` | Generate a fresh connector key with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` and update Claude. |
| `PUBLIC_URL is required (your deployed https URL, no trailing slash).` | Set `PUBLIC_URL` to the address people reach, such as `https://whoop-mcp-yourname.fly.dev`. |
| `PUBLIC_URL must start with https://, got '<url>'. Over http the connector secret and WHOOP's sign-in code would cross the network unencrypted; http:// is accepted only for localhost, 127.0.0.1 or [::1], for local development.` | Use the `https://` address people reach. Plain `http://` works only for a server on your own machine. To try hosted mode from a laptop, `start.sh` gives you an `https://` tunnel address. |
| `MCP_SECRET must be set to a long random string (>=24 chars). Generate with: python -c "import secrets; print(secrets.token_urlsafe(32))"` | Generate one with that command and set it. |
| `CLIENT_IP_HEADER takes Fly-Client-IP, CF-Connecting-IP or X-Forwarded-For, the header your proxy puts the client's address in; got '<value>'.` | Set the one your proxy sets, or leave it empty. See [step 3 of the Docker guide](hosted-docker.md#3-put-it-behind-https). |

### "Incorrect connector secret" on `/auth`

**Fix:** enter the exact value of `MCP_SECRET`, not the whole connector URL.

### WHOOP shows an error instead of the consent page

**Cause:** the redirect URL on your WHOOP app must be exactly `PUBLIC_URL` plus `/auth/callback`, for example `https://whoop-mcp-yourname.fly.dev/auth/callback`.

**Fix:** add that URL to your app in the Developer Dashboard. If `PUBLIC_URL` changes, update it in both places.

### "Authorization expired or was declined."

**Cause:** one of these:

- You declined on WHOOP's page.
- More than 10 minutes passed between entering the secret and approving.
- The server restarted in between, or a second instance received the callback. Pending sign-ins live in the server's memory, so the callback must reach the same running instance.

**Fix:** open `/auth` and try again. Run a single instance: the README's Fly.io steps use `fly deploy --ha=false` for this reason.

### "WHOOP authorization failed. Check the app credentials and callback URL."

**Cause:** WHOOP refused to swap the code for tokens. Usually `WHOOP_CLIENT_SECRET` or `WHOOP_CLIENT_ID` is wrong.

**Fix:** copy both again from the Developer Dashboard, update the secrets, redeploy and visit `/auth`.

### claude.ai can't connect, or shows no tools

1. **Check the URL.** Use `https://YOUR-HOST/mcp` in bearer mode or `https://YOUR-HOST/<MCP_SECRET>/mcp` in path mode. A 404 can mean the server is running a different mode. Check deployed settings before entering a secret.
2. **Check the server is up:** `https://YOUR-HOST/health` should return `{"ok":true}`.
3. **HTTPS on port 443.** Anthropic's docs say claude.ai only reaches servers on the public internet over HTTPS on port 443.
4. **Sign-in method.** In bearer mode choose **API key** and **Authorization: Bearer**, then enter only `MCP_SECRET`. A missing or incorrect key gives a 401. In path mode choose **No sign-in**.
5. **Turn it on in the chat:** **+**, **Connectors**, then the WHOOP connector.
6. **Plan limits:** on Team and Enterprise plans only Owners and Primary Owners can add custom connectors. See the [claude.ai guide](clients/claude-ai.md).

<a id="too-many-attempts"></a>

### "Too many attempts at the connector secret from your address. Try again in `<n>` minutes."

**Cause:** 20 attempts at the connector secret came from your address within 15 minutes. Each secret entered at `/auth` counts. Incorrect keys sent in the configured path or header also count. Until the 15 minutes are up, the server answers that address `429` on every path but `/health` and `/auth/callback`, the right connector URL included. With `WHOOP_MCP_LOG=info` the server's log says when an address reaches the limit, without naming it.

If you are locked out though only someone else was guessing, the server counts every request against its proxy's address: it is behind a proxy and doesn't know which header holds the client's address.

**Fix:** correct the connector URL or the secret, then wait the minutes shown, or restart the server, which clears the counts. Behind a proxy, set `CLIENT_IP_HEADER` to the header it puts the client's address in ([step 3 of the Docker guide](hosted-docker.md#3-put-it-behind-https)). On Fly.io the server uses `Fly-Client-IP` without it, and `start.sh` sets `CF-Connecting-IP` for its tunnel.

### Tools say "No refresh token. Visit /auth on your server to reconnect WHOOP."

**Cause:** the server has no tokens. Either you haven't finished `/auth` yet, or the tokens were lost on restart because the token file isn't on persistent storage. The Docker image keeps them at `/data/tokens.json` (its `TOKEN_STORE_PATH`). `python server.py` without that variable uses `./tokens.json`.

**Fix:** visit `/auth`. If it happens after every restart or deploy, put the tokens on a volume. The Docker image and `fly.toml` use `/data/tokens.json`, with the Fly volume `whoop_data` mounted at `/data`. With plain Docker, mount a volume at `/data`.

### Tools say "Refresh failed: `<status>` `<WHOOP's reply>`. Visit /auth on your server to reconnect WHOOP."

**Cause:** WHOOP refused the stored refresh token (see [Refresh failed](#refresh-failed) for how rotation works). In hosted mode, check `WHOOP_REFRESH_TOKEN` too: the server falls back to it whenever no token is stored, but it stops working after the first refresh. If the token file is lost, that old value fails.

**Fix:** remove `WHOOP_REFRESH_TOKEN` if you set it (`fly secrets unset WHOOP_REFRESH_TOKEN` on Fly.io), make sure tokens are on a volume, and visit `/auth`.

### Testing with `start.sh` and a cloudflared tunnel

The tunnel's address changes every time it restarts. `start.sh` updates `PUBLIC_URL` in `.env` for you, but you have to update the redirect URL on your WHOOP app and the connector URL in claude.ai yourself.

`start.sh` runs the server on `127.0.0.1:8080`, so only the tunnel reaches it: another device on your network gets no answer at port 8080 of your computer, so use the tunnel address there too. The script sets `HOST=127.0.0.1` and `CLIENT_IP_HEADER=CF-Connecting-IP` itself, over any values in `.env`.

### The connector URL leaked

In path mode the full URL exposes the key. In bearer mode the key is sent separately. If the key leaked, replace `MCP_SECRET`, redeploy and update the credential in Claude. See the [connector guide](clients/claude-ai.md).

## Turn on debug logs

When an error doesn't say enough, set `WHOOP_MCP_LOG` in the server's environment and restart it:

- `info`: one line for each tool call (name, arguments, OK or failed, time taken), each token refresh and, in hosted mode, each sign-in step, including why a callback was refused.
- `debug`: also each WHOOP request (path, query, status, time taken) and each page a summary tool reads.
- Unset or `off` (the default): nothing.

For a local client, add it to the server's `env` the same way as `WHOOP_MCP_HOME` [above](#doctor-works-in-a-terminal-but-the-client-says-whoop-isnt-connected), for example `"env": { "WHOOP_MCP_LOG": "debug" }`, then restart the client and read its log ([where each client keeps it](#your-client-doesnt-show-the-tools)). For hosted mode, set it like the other variables (in `.env`, or `fly secrets set WHOOP_MCP_LOG=debug` on Fly.io) and read the server's output (`fly logs`). `whoop-mcp doctor` and `whoop-mcp auth` print their own messages and don't use it.

Logs go to stderr only; stdout stays reserved for MCP messages. A refresh in the middle of a call looks like this:

```text
2026-12-09 14:03:11,402 whoop-mcp DEBUG tool get_recent_recovery(days=7, limit=25, next_token=None) started
2026-12-09 14:03:11,500 whoop-mcp DEBUG GET /developer/v2/recovery params={'start': '2026-12-02T14:03:11.000Z', 'end': '2026-12-09T14:03:11.000Z', 'limit': 25} -> 401 in 96 ms
2026-12-09 14:03:11,501 whoop-mcp INFO token refresh: started
2026-12-09 14:03:11,725 whoop-mcp INFO token refresh: WHOOP answered 200 in 224 ms
2026-12-09 14:03:11,727 whoop-mcp INFO token refresh: finished, new tokens saved
2026-12-09 14:03:11,836 whoop-mcp DEBUG GET /developer/v2/recovery params={'start': '2026-12-02T14:03:11.000Z', 'end': '2026-12-09T14:03:11.000Z', 'limit': 25} -> 200 in 108 ms
2026-12-09 14:03:11,837 whoop-mcp INFO tool get_recent_recovery(days=7, limit=25, next_token=None) ok in 435 ms
```

The logs never contain tokens, your Client Secret, authorization codes, the connector secret or `Authorization` headers ([what is never logged](security.md#what-the-debug-logs-never-contain)), and no records from WHOOP's replies. They do contain tool arguments, record ids in paths and dates, so look a log over before you share it, and set `WHOOP_MCP_LOG` back to `off` when you're done.

## Still stuck

Open a [setup question or bug report](https://github.com/workblock100/whoop-mcp/issues/new/choose). The form asks for:

- **Mode:** local, demo or hosted.
- **Client** and its version, and your **operating system**.
- **A [debug log](#turn-on-debug-logs)**, if you have one. Look it over first: it holds tool arguments and record ids.
- **The output of `whoop-mcp doctor --json`.** It holds no secrets and none of your WHOOP data: the whoop-mcp and Python versions, your platform, the config folder path (which may show your username), whether credentials and tokens were found (never their values), whether `auth` could listen for WHOOP's reply, which read scopes and whether a refresh token are missing from your sign-in, and whether a test call to WHOOP worked, with the error if it didn't. With uvx, run `uvx mcp-whoop doctor --json`. For a hosted server in Docker, run `docker exec <container> python -m whoop_mcp doctor --json`, since the image has no `whoop-mcp` command.

Remove all OAuth tokens, client secrets, connector keys, Authorization headers and private URLs. State whether you use path or bearer mode. Leave out real health data too.

For security problems, follow [SECURITY.md](../SECURITY.md) instead of opening an issue.

See also the [FAQ](faq.md).
