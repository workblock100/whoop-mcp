# Client setup guides

Short setup guides for each MCP client. Each one follows that client's official docs and lists the page it used at the bottom. Client menus and file formats change often. If a step does not match what you see, follow the client's own docs.

| Client | Guide | Runs the server |
|---|---|---|
| Codex CLI and IDE extension | [codex.md](codex.md) | On your machine |
| Claude Code | [claude-code.md](claude-code.md) | On your machine |
| Claude Desktop | [claude-desktop.md](claude-desktop.md) | On your machine |
| Cursor | [cursor.md](cursor.md) | On your machine |
| VS Code | [vscode.md](vscode.md) | On your machine |
| claude.ai web and mobile | [claude-ai.md](claude-ai.md) | Hosted mode only |

For every local client, first do steps 1 and 2 of the [Quickstart](../../README.md#quickstart-about-5-minutes): create your WHOOP developer app, then run `whoop-mcp auth` once.

## One command

`whoop-mcp add` does the setup for you:

```bash
uvx mcp-whoop add claude-desktop   # or cursor, vscode, codex, claude-code
```

- **Claude Desktop, Cursor and VS Code:** it adds the `whoop` entry to the client's config file and leaves every other setting and server as they were. It first saves the old file next to it as `<file>.<date>-<time>.bak`. If the file doesn't exist, it creates it.
- **Codex and Claude Code:** it writes nothing and runs nothing. It prints the client's own command (`codex mcp add whoop -- uvx mcp-whoop`, `claude mcp add --transport stdio whoop -- uvx mcp-whoop`) for you to run.
- Running it again changes nothing. `--dry-run` prints the change without writing it. `--demo` adds the [demo server](../demo.md) as `whoop-demo` instead.
- If the file isn't valid JSON, for example because it has comments, it changes nothing and prints the entry to add yourself.

Then restart the client, as the command says.

| Client | File it changes |
|---|---|
| Claude Desktop | `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows). The Microsoft Store version on Windows may keep its own copy under `%LOCALAPPDATA%\Packages\Claude_…\LocalCache\Roaming\Claude\`; when that copy exists, the app reads it, so that's the one changed. Claude Desktop's docs give no Linux path, so on Linux it prints the entry instead. |
| Cursor | `~/.cursor/mcp.json` |
| VS Code | Your default profile's `mcp.json`: `%APPDATA%\Code\User\mcp.json` (Windows), `~/Library/Application Support/Code/User/mcp.json` (macOS), `~/.config/Code/User/mcp.json` (Linux). For another profile, or the Copilot config file, see [vscode.md](vscode.md). |

`add` is new in version 0.2.1. If `uvx mcp-whoop add` says there is no such command, uv is still using a cached 0.2.0: run `uvx mcp-whoop@latest add CLIENT` once. With pipx, run `pipx upgrade mcp-whoop` first.

Once it works, try the [example questions](../example-questions.md).
