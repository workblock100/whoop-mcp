# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow semantic versioning.

## [Unreleased]

### Added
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
- Claude Desktop extension: `manifest.json` (MCPB manifest 0.4, `uv` server type) with optional
  Client ID and Client Secret settings. A new workflow packs and checks the `.mcpb` on every pull
  request and attaches it to the GitHub Release of each version tag.
- One-click install links for Cursor and VS Code in their client guides, and a root `.mcp.json`
  for directories that read one.
- Documentation site (MkDocs with Material for MkDocs): install steps and client guides,
  example questions, example output generated from made-up data by
  `scripts/gen_example_output.py`, a comparison with other WHOOP MCP servers, security notes and
  this changelog. A new workflow builds it with `--strict` on every pull request and publishes it
  to GitHub Pages from `main` once Pages is turned on.

### Changed
- An unfilled `${...}` placeholder or blank value in `WHOOP_CLIENT_ID` or `WHOOP_CLIENT_SECRET` no
  longer hides the credentials saved by `whoop-mcp auth`.

## [0.2.0] - 2026-12-07

### Added
- Local mode: `whoop-mcp` runs over stdio for Codex, Claude Desktop, Claude Code, Cursor and other
  MCP clients, with no server or tunnel to run.
- `whoop-mcp auth`: one-time WHOOP sign-in through a short-lived localhost listener.
- `whoop-mcp doctor`, `config`, `logout` and `hosted` commands.
- `get_trends` tool: averages, ranges and direction of change over up to 90 days.
- `get_strain_vs_next_night` tool: pairs each day's strain with the following night's sleep and
  the next morning's recovery and HRV, then compares high-strain days (top third) with the rest.
  Returns a message instead of numbers when either group has fewer than 4 days.
- `get_weekly_summary` tool: one row per ISO week (Monday start, UTC) with average recovery, HRV,
  resting heart rate, hours asleep, sleep performance, average and total day strain, and workout
  count, for up to 26 weeks.
- `next_token` paging on every list tool.
- Read-only annotations on every tool.
- Installable package (`pyproject.toml`) with `whoop-mcp` and `mcp-whoop` commands.
- Tests for local sign-in, config, CLI, paging, trends and a full stdio launch. CI on Python 3.11 to
  3.13, plus package, Docker and `pip-audit` jobs, and Dependabot.
- SECURITY.md, CONTRIBUTING.md, AGENTS.md, CODE_OF_CONDUCT.md, issue and pull request templates,
  including a setup-question form.
- Setup guides for Codex, Claude Code, Claude Desktop, Cursor, VS Code and claude.ai in
  `docs/clients/`, and a list of example questions.
- `twine check --strict` on every build, so the PyPI page renders.

### Changed
- Code moved into the `whoop_mcp` package. `server.py` and `whoop_client.py` remain as entry points
  for existing hosted deployments.
- Dependencies pinned in `requirements.txt` for Docker and CI.

## [0.1.0] - 2026-06-05

### Added
- Hosted Streamable HTTP server for claude.ai custom connectors, with WHOOP OAuth and refresh-token
  rotation, deployable to Fly.io or Docker.
