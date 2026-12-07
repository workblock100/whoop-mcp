"""Entry point of the Claude Desktop extension (MCP Bundle, see manifest.json).

Claude Desktop runs `uv run --directory <extension folder> mcpb/server.py`. uv installs
this project and its dependencies from pyproject.toml into the extension's own .venv,
then this file starts the stdio server, the same as running `whoop-mcp`.
"""
import sys
from pathlib import Path

# Import from the bundled source even if the project itself was not installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from whoop_mcp.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(["serve"]))
