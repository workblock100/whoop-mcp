# Notes for coding agents (Codex, Claude Code and others)

- Python 3.11+. Install with `pip install -r requirements.txt`.
- Run the full suite with `python -m unittest discover -s tests -v`. It must pass before any PR.
- CI also type-checks the package with `python -m mypy` (settings in `pyproject.toml`, install
  with `pip install -e ".[dev]"`) and fails if test coverage drops below `fail_under`. Fix type
  errors with annotations; never add a bare `# type: ignore`.
- Tests use synthetic data and `httpx.MockTransport`. Never call the real WHOOP API from tests and
  never commit tokens, client secrets, connector URLs or real health data.
- Every tool must stay read-only and carry the `READ_ONLY` annotation in `whoop_mcp/tools.py`.
- In stdio mode nothing may print to stdout except MCP messages; use stderr for anything else.
- Keep `server.py` working: Docker and Fly.io deployments run it directly.
- Record user-visible changes in `CHANGELOG.md` under "Unreleased".
