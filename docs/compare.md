# How it compares

Checked on December 8, 2026.

This page puts whoop-mcp next to other open-source MCP servers for WHOOP data, so you can pick the one that fits how you want to sign in and where you want it to run. Every cell comes from that project's own README and source code at the commit listed under [Sources](#sources), not from search results. Where a project's files don't say, the cell reads "not stated". Projects change, so check each repository for its current state.

**Which projects.** A GitHub search for `whoop mcp`, sorted by stars, on December 8, 2026. The table keeps the five highest-ranked repositories whose main purpose is an MCP server for WHOOP data. Multi-source health data aggregators, coaching skills, registries and servers for other services were left out.

## At a glance

| Project | How it signs in to WHOOP | Where it runs | Read-only | Language | License | Multi-day trend or summary tools |
|---|---|---|---|---|---|---|
| [workblock100/whoop-mcp](https://github.com/workblock100/whoop-mcp) (this project) | WHOOP's official OAuth developer API (v2), with your own WHOOP developer app. `whoop-mcp demo` needs no sign-in: it serves built-in sample data | On your computer over stdio by default; optional self-hosted Streamable HTTP server for claude.ai | Yes: read scopes plus `offline`, and no tool changes anything | Python | MIT | Yes: `get_trends`, `get_weekly_summary`, `get_strain_vs_next_night`, `get_sleep_debt`, `get_baseline_check`, `get_sleep_timing`, `get_sleep_stages`, `get_workout_breakdown` |
| [shashankswe2020-ux/whoop-mcp](https://github.com/shashankswe2020-ux/whoop-mcp) (npm `whoop-ai-mcp`) | WHOOP's official OAuth developer API (v2), with your own WHOOP developer app | On your computer over stdio by default; `MCP_TRANSPORT=http` for a server you host yourself (Docker) | Reads WHOOP only. In local mode, `log_race_result` and `annotate_workout` save to local files and `open_performance_dashboard` starts a local dashboard | TypeScript | MIT | Yes: `get_weekly_summary`, `get_trend`, `compare_periods`, `get_baselines` and others |
| [thebriangao/totem](https://github.com/thebriangao/totem) | Your WHOOP account login in a browser window on app.whoop.com; then WHOOP's private app API, not the developer API (its README says so) | On your computer, or on a cloud server you run (Cloudflare Workers, Fly.io, Railway or Docker) | No: 17 of its 41 tools change data in your WHOOP account, for example `whoop_activity_log` and `whoop_journal_log`. Its README says each shows a preview and waits for confirmation | TypeScript | MIT text, with an added notice in its LICENSE file | Yes: `whoop_trend` |
| [ctvidic/whoop-mcp-server](https://github.com/ctvidic/whoop-mcp-server) | Your WHOOP email and password, set in `config/.env` and passed to the `whoop` Python package. Which WHOOP API that package uses: not stated | On your computer over stdio. The repository also has a separate HTTP API server (FastAPI) that isn't MCP | Yes: every tool reads | Python | README says MIT; the repository has no LICENSE file | One: `get_average_strain(days)`. Other tools return records |
| [RomanEvstigneev/whoop-mcp-server](https://github.com/RomanEvstigneev/whoop-mcp-server) | WHOOP's official OAuth developer API (v1), through the project's own OAuth app at an appspot.com address (`setup.py` calls it "our OAuth app"): the code exchange and token refreshes go through that service, and you don't register a developer app | On your computer over stdio (Python). A separate TypeScript version in `smithery/` runs on Smithery's hosting | Yes: read scopes, and every WHOOP call reads | Python; TypeScript for the Smithery version | MIT | No: tools return records |
| [yuridivonis/whoop-mcp-server](https://github.com/yuridivonis/whoop-mcp-server) | WHOOP's official OAuth developer API (v2), with your own WHOOP developer app | A server you host yourself over HTTP, with a password sign-in for each app (Railway or Docker). `MCP_MODE=stdio` serves local clients after WHOOP is connected in HTTP mode | Yes: read scopes, and data tools are marked read-only | TypeScript | MIT | Yes: `get_recovery_trends`, `get_sleep_analysis`, `get_strain_history` and `get_workouts` return each day plus averages or totals |

## Sources

What each row was checked against. "README" is the repository's README.md at that commit.

| Project | Commit checked | Files read |
|---|---|---|
| workblock100/whoop-mcp | this site's own commit | README.md, `whoop_mcp/client.py` (scopes), `whoop_mcp/tools.py`, `whoop_mcp/hosted.py`, `whoop_mcp/demo.py`, LICENSE |
| shashankswe2020-ux/whoop-mcp | [`fb549be`](https://github.com/shashankswe2020-ux/whoop-mcp/tree/fb549be) | README.md, `references/deployment.md`, `src/api/endpoints.ts` (OAuth and v2 API URLs), `src/index.ts` (`MCP_TRANSPORT`), `src/server.ts` (tool annotations), `package.json`, LICENSE |
| thebriangao/totem | [`ef9b050`](https://github.com/thebriangao/totem/tree/ef9b050) | README.md, TOOLS.md (tools marked "changes data"), `src/cli/browser_login.ts`, `src/whoop/constants.ts`, `src/tools/annotations.ts`, LICENSE |
| ctvidic/whoop-mcp-server | [`875d44a`](https://github.com/ctvidic/whoop-mcp-server/tree/875d44a) | README.md, `src/whoop_server.py` (sign-in and every tool), `src/whoop_http_server.py`, `pyproject.toml`; no LICENSE file at this commit |
| RomanEvstigneev/whoop-mcp-server | [`e004c1b`](https://github.com/RomanEvstigneev/whoop-mcp-server/tree/e004c1b) | README.md, SECURITY.md, `setup.py`, `src/config.py` (OAuth service, API base and scopes), `src/whoop_mcp_server.py`, `smithery/README.md`, `smithery/src/index.ts`, LICENSE |
| yuridivonis/whoop-mcp-server | [`19283d9`](https://github.com/yuridivonis/whoop-mcp-server/tree/19283d9) | README.md, `src/config.ts` and `src/index.ts` (`MCP_MODE`), `src/tools.ts` (annotations), `packages/whoop-client/src/client.ts` (OAuth and v2 API URLs), LICENSE |

Something here out of date or wrong? [Open an issue](https://github.com/workblock100/whoop-mcp/issues) with a link to the file that shows it.
