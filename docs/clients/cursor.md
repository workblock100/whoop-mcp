# Cursor

Cursor's MCP docs at cursor.com now redirect to the Grok Build docs on docs.grok.com. That page still documents the `.cursor/mcp.json` files used below. If your version differs, check your client's docs.

## Before you start

Do steps 1 and 2 of the [Quickstart](../../README.md#quickstart-about-5-minutes): create your WHOOP developer app and run `whoop-mcp auth` once.

## One-click install

[Add WHOOP MCP to Cursor](cursor://anysphere.cursor-deeplink/mcp/install?name=whoop&config=eyJ0eXBlIjoic3RkaW8iLCJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyItLWZyb20iLCJnaXQraHR0cHM6Ly9naXRodWIuY29tL3dvcmtibG9jazEwMC93aG9vcC1tY3AiLCJ3aG9vcC1tY3AiXX0%3D)

If clicking the link does nothing (GitHub may not open `cursor://` links), copy this into your browser's address bar:

```text
cursor://anysphere.cursor-deeplink/mcp/install?name=whoop&config=eyJ0eXBlIjoic3RkaW8iLCJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyItLWZyb20iLCJnaXQraHR0cHM6Ly9naXRodWIuY29tL3dvcmtibG9jazEwMC93aG9vcC1tY3AiLCJ3aG9vcC1tY3AiXX0%3D
```

It adds the same `whoop` entry as the manual setup below, using the `git+` install command. Once `mcp-whoop` is on PyPI, the link will switch to the shorter `uvx mcp-whoop`.

## Manual setup

### 1. Pick a file

- Every project: `~/.cursor/mcp.json` in your home folder.
- One project: `.cursor/mcp.json` in that project.

### 2. Add the server

If the file already has an `mcpServers` object, add only the `whoop` entry inside it.

```json
{
  "mcpServers": {
    "whoop": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "git+https://github.com/workblock100/whoop-mcp", "whoop-mcp"]
    }
  }
}
```

The docs' field table marks `"type": "stdio"` as required, though some of their examples leave it out. Including it is the safe choice.

`command` must be on your system path or be a full path. If `uvx` is not found, use the full path from `which uvx` (macOS, Linux) or `where uvx` (Windows).

## Check it

Open **Customize** in the sidebar, find `whoop`, and make sure its toggle is on. By default you are asked to approve each MCP tool call.

For errors, open the Output panel (Cmd+Shift+U on macOS, Ctrl+Shift+U elsewhere) and pick **MCP Logs** from the dropdown.

Hosted cloud agents do not read `~/.cursor/mcp.json`. This setup is for the editor and the Grok Build terminal app on your own machine.

## If it does not start

Run this in a terminal to check credentials and tokens:

```bash
uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp doctor
```

Source: https://docs.grok.com/build/agents-window/mcp (checked Dec 2026). https://cursor.com/docs/mcp redirects there.
Source: https://docs.grok.com/build/agents-window/mcp/install-links (checked Dec 2026). https://cursor.com/docs/mcp/install-links redirects there.
