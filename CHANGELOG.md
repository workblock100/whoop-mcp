# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow semantic versioning.

## [Unreleased]

### Changed

- The release verification guide now uses the files and Docker image from 0.3.0.

## [0.3.0] - 2026-12-26

### Added

- Hosted servers can set `MCP_AUTH_MODE=bearer` and accept an API key at
  `/mcp`. This keeps the connector secret out of URL logs. Existing installations keep
  the default secret path. See the [Render setup guide](docs/hosted-render.md).
- The `weekly_check_in` MCP prompt compares the last 7 days with the last 28 and lists the
  week's workouts. It works in local, hosted and demo sessions.
- The README now shows the sample-data demo and an illustrated guide to the WHOOP app settings.

### Fixed

- WHOOP reads now retry a rate-limited page up to three times, with at most 30 seconds of
  waiting across a collection. A persistent limit gives a clear message about when to retry.
- `get_today` keeps the other sections if a request times out or loses its connection. The
  affected section reports the error type without exposing request details.

## [0.2.1] - 2026-12-13

### Added
- `whoop-mcp add CLIENT` sets up Claude Desktop, Cursor or VS Code in one command. It adds the
  `whoop` entry to the client's config file, keeps everything else, saves a timestamped backup
  first and refuses a file that isn't valid JSON. For Codex and Claude Code it prints their own
  one-line command. `--dry-run` shows the change; `--demo` adds `whoop-demo`. `whoop-mcp`
  started from a terminal now says it is the MCP server waiting for a client, then serves as
  before. See `docs/clients/README.md`.
- A weekly check that installs the newest `mcp-whoop` from PyPI with `uvx` and with `pipx` on
  Linux, macOS and Windows, then runs `--version`, `doctor` and the demo server over stdio. It
  also runs after each release (`.github/workflows/pypi-smoke.yml`).
- A weekly walk of the Quickstart on fresh Linux, macOS and Windows runners
  (`.github/workflows/onboarding.yml`): it installs uv or pipx as the docs say, opens a new
  terminal and runs each documented command, up to the WHOOP sign-in and the demo in Claude Code
  and Codex, recording what each prints. The Quickstart now shows how to install uv, what `auth`
  and `doctor` print, and the Developer Dashboard steps from WHOOP's docs.
- Every tool has a short title in plain words, such as "Today's recovery, sleep and strain" for
  `get_today`, which MCP clients can show in tool lists and approval prompts instead of the name.

### Changed
- Install instructions use the PyPI package: `uvx mcp-whoop` and `pipx install mcp-whoop` in the
  README, docs, examples, one-click links, `.mcp.json`, the Claude Desktop extension's setup steps
  and `whoop-mcp config`. The README keeps the GitHub form for installing from source.
- `get_today` reads its cycle, recovery and sleep at once instead of one after another.
- Tested on Python 3.11 to 3.15.
- "Verifying a release" in `docs/security.md` lists which release files are attested (the
  `.mcpb` isn't), with a command for each and the output of a passing check. The new
  `verify-release.yml` workflow runs those commands against the published release when the
  page changes.
- `whoop-mcp auth` says in plain words why a sign-in failed and what to fix (a redirect URL or
  Client ID the WHOOP app doesn't match, a wrong Client Secret, a scope not ticked, declined
  consent, an old WHOOP tab, a busy port, no browser or SSH, WHOOP unreachable), and warns when
  WHOOP grants fewer scopes or no refresh token. `doctor` reports a busy sign-in port, scopes
  missing from the saved sign-in, a missing refresh token and an unreachable WHOOP the same way.
- `whoop-mcp auth` and its messages point to the WHOOP Developer Dashboard, where apps are made,
  and its last line names `whoop-mcp add`. The Windows docs say `where.exe uvx`, which works in
  PowerShell, where `where` is another command.
- Before `whoop-mcp auth` asks for the Client ID and Secret, it says what the WHOOP app needs:
  the Redirect URL that run uses, the scopes to tick and the Developer Dashboard's address.

### Security
- Hosted mode checks the `Origin` header, as the MCP spec requires: a request whose `Origin` isn't
  `PUBLIC_URL`'s, `https://claude.ai` or listed in the new `EXTRA_ALLOWED_ORIGINS` gets 403;
  requests without one are answered as before.

## [0.2.0] - 2026-12-10

### Added
- Local mode: `whoop-mcp` runs over stdio for Codex, Claude Desktop, Claude Code, Cursor and other
  MCP clients, with no server or tunnel to run.
- `whoop-mcp auth`: one-time WHOOP sign-in through a short-lived localhost listener.
- `whoop-mcp doctor`, `config`, `logout` and `hosted` commands.
- `whoop-mcp demo`: the same stdio server and tools on about 120 days of made-up sample data, with
  no WHOOP account, sign-in or network. Every result is labelled as sample data. See `docs/demo.md`.
- `get_trends` tool: averages, ranges and direction of change over up to 90 days.
- `get_strain_vs_next_night` tool: pairs each day's strain with the following night's sleep and
  the next morning's recovery and HRV, then compares high-strain days (top third) with the rest.
  Returns a message instead of numbers when either group has fewer than 4 days.
- `get_weekly_summary` tool: one row per ISO week (Monday start, UTC) with average recovery, HRV,
  resting heart rate, hours asleep, sleep performance, average and total day strain, and workout
  count, for up to 26 weeks.
- `get_sleep_debt` tool: WHOOP's sleep need (baseline plus sleep debt and recent strain, minus
  recent naps) against hours asleep for each of the last 1 to 90 main sleeps, with hours short per
  night, averages, total hours short, nights that met the need, and the newest need by part.
- `get_baseline_check` tool: the newest scored recovery's recovery score, HRV, resting heart rate,
  SpO2 and skin temperature compared with the user's own previous 7 to 90 days (average, standard
  deviation, usual range of average ± 1.5 SD, and above, below or within). Each metric needs 7
  baseline days. A comparison with the user's own history, not a medical alert.
- `get_sleep_timing` tool: average, spread (standard deviation in minutes), earliest and latest
  local sleep start and end times over the last 5 to 90 main sleeps, using each record's
  `timezone_offset` and averaging times either side of midnight correctly.
- `next_token` paging on every list tool.
- Read-only annotations on every tool.
- Installable package (`pyproject.toml`) with `whoop-mcp` and `mcp-whoop` commands.
- Claude Desktop extension: `manifest.json` (MCPB manifest 0.4, `uv` server type) with optional
  Client ID and Client Secret settings. A new workflow packs and checks the `.mcpb` on every pull
  request and attaches it to the GitHub Release of each version tag.
- One-click install links for Cursor and VS Code in their client guides, and a root `.mcp.json`
  for directories that read one.
- Listing files for the Gemini CLI extensions gallery (`gemini-extension.json`) and the LobeHub MCP
  marketplace (`lhm.plugin.json`), and a workflow that checks all four directory files.
- Hosted-mode Docker image for linux/amd64 and linux/arm64, published to
  `ghcr.io/workblock100/whoop-mcp` on each version tag, and `docs/hosted-docker.md` on running it.
- `examples/`: copy-ready configs for each client and a Python MCP client, checked in CI.
- Documentation site (MkDocs with Material for MkDocs): install steps and client guides,
  example questions, example output generated from made-up data by
  `scripts/gen_example_output.py`, a comparison with other WHOOP MCP servers, security notes and
  this changelog. A new workflow builds it with `--strict` on every pull request and publishes it
  to GitHub Pages from `main` once Pages is turned on.
- `docs/cookbook.md`: 20 questions with the tool calls and fields that answer them, and what the
  WHOOP API can't answer.
- `docs/troubleshooting.md` and `docs/faq.md`: each message whoop-mcp shows with its cause and fix,
  and short answers to common questions.
- `docs/architecture.md`: how the server is put together, for contributors.
- `docs/why-summaries.md` and `scripts/measure_context.py`: how much less a client reads with the
  summary tools than with the raw list tools, measured on invented data and rechecked in CI.
- Tests for local sign-in, config, CLI, paging, trends and a full stdio launch. CI on Python 3.11 to
  3.13, plus package, Docker and `pip-audit` jobs, and Dependabot.
- CI on Windows and macOS, and end-to-end tests of hosted mode.
- mypy type check and branch coverage (fails below 75%) in CI.
- ruff lint check in CI, and a pre-commit hook for it.
- Hypothesis property tests for the summary math.
- Release checks on every pull request: all versions must match, the built files must carry the
  `mcp-name:` line, and `server.json` must validate. `mcp-publisher` is pinned and its signature
  is verified.
- SECURITY.md, CONTRIBUTING.md, AGENTS.md, CODE_OF_CONDUCT.md, issue and pull request templates,
  including a setup-question form.
- Setup guides for Codex, Claude Code, Claude Desktop, Cursor, VS Code and claude.ai in
  `docs/clients/`, and a list of example questions.
- `twine check --strict` on every build, so the PyPI page renders.
- Typed output schemas for the seven summary tools (`whoop_mcp/schemas.py`), so MCP clients get an
  `outputSchema` and `structuredContent`. The text content is unchanged.
- `docs/sample-session.md`: a real demo-mode session made by `scripts/gen_sample_session.py` and
  rechecked in CI. `WHOOP_MCP_DEMO_NOW` pins demo mode's clock.
- `docs/recipes/weekly-report.md` and `examples/weekly-report/`: a weekly report written on a
  schedule by Codex or Claude Code, with a demo-mode version.
- CodeQL and OpenSSF Scorecard scanning, and third-party actions in the release and publish
  workflows pinned by commit.
- Every build installs the wheel and the sdist in a clean environment and runs them in demo mode
  before anything is published.
- `get_workout_breakdown` tool: workouts by sport over up to 90 days, with count, minutes, strain,
  kilojoules and time in each heart rate zone, plus totals across sports.
- `whoop://glossary` MCP resource and `docs/glossary.md`: what each WHOOP metric means, its API field
  and its unit.
- `whoop-mcp doctor --json` prints the result as JSON on stdout (never any secret); without the flag the
  output is unchanged (#48, by jeanluyac-sketch).
- `examples/openai-agents/`: the demo server from the OpenAI Agents SDK, and hosted mode as a remote MCP
  server in the Responses API.
- `docs/recipes/morning-readiness.md` and `examples/morning-readiness/`: a short morning note from Codex
  or Claude Code on a schedule, with a demo-mode version.
- `.devcontainer/` and `docs/codespaces.md`: try the project in GitHub Codespaces, with the demo server
  in VS Code chat.
- `docs/privacy.md`, `docs/threat-model.md` and `docs/inspector.md` (testing by hand with the MCP
  Inspector).
- Release builds carry GitHub build provenance attestations, and each GitHub Release gets a CycloneDX
  SBOM; the Docker image is attested too. `docs/security.md` shows how to verify them.
- Docker image: OCI labels, a health check on `/health`, and a `.dockerignore`.
- PyPI metadata: documentation and source links, keywords, classifiers and a `py.typed` marker.
- Tests: tool contract tests for the local, demo and hosted servers, WHOOP client edge cases,
  Hypothesis property tests for demo mode, and tests for paths CI coverage missed.
- `get_sleep_stages` tool: minutes of light, deep (slow wave), REM and awake for each of the last 1
  to 90 main sleeps and on average, with each stage's share of time in bed, sleep cycles,
  disturbances and sleep efficiency. Naps and unscored sleeps are left out and counted.
- `WHOOP_MCP_LOG=info` or `debug` turns on logging to stderr: tool calls, token refreshes, hosted
  sign-in steps and, at `debug`, each WHOOP request. Tokens, secrets and codes are scrubbed from
  every line. See "Turn on debug logs" in `docs/troubleshooting.md`.
- The bug report and setup-question forms ask for the mode, client, OS and `doctor --json` output,
  and warn against pasting tokens, the Client Secret or a connector URL.
- Codex and Claude Code plugins: the repository is a plugin marketplace for both, with one plugin
  that adds the `whoop` server and a read-only weekly review skill. CI checks every documented Codex
  command and the plugin install against the current Codex CLI.
- The PyPI description gets absolute GitHub links at build time, so the README's links work on
  pypi.org; CI checks the built wheel and sdist for relative links.

### Changed
- `days` out of range is now an error with a clear message instead of a silent clamp: the list tools
  (`get_recent_recovery`, `_sleep`, `_workouts`, `_cycles`) reject values below 1, and `get_trends`
  rejects values below 1 or above 90 (#47, by jeanluyac-sketch). The other summary tools now do the
  same, with an error that names the tool, the argument and its range.
- `get_trends`, `get_strain_vs_next_night` and `get_weekly_summary` read their collections at the
  same time instead of one after another, with at most 4 WHOOP requests in flight at once.
- `whoop-mcp doctor` (and `doctor --json`) reports whether the token and credential files are
  private, and any setting it ignored.
- The docs' tool lists, example questions, settings and architecture notes match the code again,
  and the Codex guides suggest `startup_timeout_sec = 60`, since Codex already waits 30 seconds.
- Every tool's annotations say `destructiveHint: false` explicitly, as some clients treat a missing
  hint as true.
- Demo mode shows a record only once its `updated_at` has passed.
- `start.sh` waits for the server and shows its log when it fails to start.
- Code moved into the `whoop_mcp` package. `server.py` and `whoop_client.py` remain as entry points
  for existing hosted deployments.
- Dependencies pinned in `requirements.txt` for Docker and CI.
- An unfilled `${...}` placeholder or blank value in `WHOOP_CLIENT_ID` or `WHOOP_CLIENT_SECRET` no
  longer hides the credentials saved by `whoop-mcp auth`.
- The README leads with demo mode and links every docs page.
- `whoop-mcp auth` saves a Client ID and Secret that came only from environment variables, so later
  launches without them can still refresh.
- `whoop-mcp logout` also removes the refresh lock file.
- `typing_extensions` is a declared dependency.

### Fixed
- A token refresh reply without an access token, or an API reply that isn't a JSON object, now raises
  a clear `WhoopAuthError` instead of a parser error.
- A `credentials.json` holding `null`, `[]` or bytes that aren't UTF-8 counts as missing instead of
  crashing every command.
- Hosted mode: spaces or newlines around settings no longer break the connector URL, a `PUBLIC_URL`
  without `http://` or `https://` is refused at start, and an unwritable `TOKEN_STORE_PATH` stops the
  server at start with a clear message instead of failing sign-in later.
- `whoop-mcp auth` opens the browser only once its callback listener is ready.
- A 0% recovery now counts as a red day in `get_trends`; before, it counted toward the average but
  in no colour.
- Hosted mode shows the "WHOOP authorization failed" page instead of a bare error 500 when WHOOP's
  token endpoint can't be reached during sign-in or answers with something that isn't JSON.
- Local sign-in no longer looks up a host name before it starts listening, which could stall it
  for about half a minute on macOS, and it says plainly when its port is busy.

### Security
- Local sign-in with a `localhost` redirect also listens on `[::1]`, so no other program on that
  address can receive WHOOP's reply, and each connection gets its own thread, so one that sends
  nothing can't stall the sign-in.
- On Windows, token and credential files are created with an owner-only access list and opened
  unshared, instead of being made private after they are created.
- Hosted mode's setup form refuses oversized bodies before it checks the secret.
- The token file is the source of truth: each process re-reads it when it changes, a refresh holds
  a lock file (on Windows too), a cancelled tool call can't lose a new refresh token, and a
  refresh reply without a refresh token keeps the current one.
- On Windows, `tokens.json` and `credentials.json` get an access list that lets only your account
  and SYSTEM open them.
- Token and credential files reach the disk before they replace the old file, and an existing
  folder is made owner-only only if it is whoop-mcp's own config folder.
- Local sign-in ignores requests with a missing or wrong `state` and keeps waiting, and on Windows
  it claims its port so no other program can share it.
- Hosted sign-in must finish in the browser that started it (a `__Host-` state cookie). Setup
  pages can't be framed, and an `MCP_SECRET` containing `{` or `}` is refused.
- Error messages quote at most 300 printable characters of WHOOP's reply, with tokens, the code
  and the client secret blanked out.
- `get_sleep`, `get_workout`, `get_cycle` and `get_recovery_for_cycle` check the id's format before
  any request, and the WHOOP client refuses a path with `?`, `#`, `%` or `..`, so an id can't reach
  another API path.
- Hosted mode answers MCP requests only for `PUBLIC_URL`'s host (plus `EXTRA_ALLOWED_HOSTS`), which
  stops DNS rebinding, and refuses an `MCP_SECRET` with fewer than 8 different characters.
- An existing `tokens.json` or `credentials.json` that others can read is made private when it is
  loaded, in local and hosted mode and on Windows too, or a warning says how to fix it. A relative
  `WHOOP_MCP_HOME`, `XDG_CONFIG_HOME` or `APPDATA` is ignored.
- Every GitHub Action is pinned by commit, and checkouts don't keep the job's token.
- Hosted mode refuses an `http://` `PUBLIC_URL` except for `localhost`, `127.0.0.1` or `[::1]`, and
  answers 429 to an address after 20 failed `POST /auth` attempts or wrong secret paths in 15
  minutes. `CLIENT_IP_HEADER` says which proxy header holds the client's address. `start.sh` runs
  the server on 127.0.0.1 only.
- The Docker image runs the server as a non-root user, pins its base image by digest and installs
  dependencies from a hash-locked file.

## [0.1.0] - 2026-06-05

### Added
- Hosted Streamable HTTP server for claude.ai custom connectors, with WHOOP OAuth and refresh-token
  rotation, deployable to Fly.io or Docker.
