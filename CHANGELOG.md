# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow semantic versioning.

## [Unreleased]

## [0.2.0] - 2026-12-07

### Added
- Local mode: `whoop-mcp` runs over stdio for Codex, Claude Desktop, Claude Code, Cursor and other
  MCP clients, with no server or tunnel to run.
- `whoop-mcp auth`: one-time WHOOP sign-in through a short-lived localhost listener.
- `whoop-mcp doctor`, `config`, `logout` and `hosted` commands.
- `get_trends` tool: averages, ranges and direction of change over up to 90 days.
- `next_token` paging on every list tool.
- Read-only annotations on every tool.
- Installable package (`pyproject.toml`) with `whoop-mcp` and `mcp-whoop` commands.
- Tests for local sign-in, config, CLI, paging, trends and a full stdio launch. CI on Python 3.11 to
  3.13, plus package, Docker and `pip-audit` jobs, and Dependabot.
- SECURITY.md, CONTRIBUTING.md, AGENTS.md, issue and pull request templates.

### Changed
- Code moved into the `whoop_mcp` package. `server.py` and `whoop_client.py` remain as entry points
  for existing hosted deployments.
- Dependencies pinned in `requirements.txt` for Docker and CI.

## [0.1.0] - 2026-06-05

### Added
- Hosted Streamable HTTP server for claude.ai custom connectors, with WHOOP OAuth and refresh-token
  rotation, deployable to Fly.io or Docker.
