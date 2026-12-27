# Claude Desktop

You can install WHOOP MCP as a Claude Desktop extension in one click, or list it in `claude_desktop_config.json` yourself.

## Before you start

Both setup methods below are for your own WHOOP data. Follow steps 1 and 2 of the [Quickstart](../../README.md#quickstart-about-5-minutes) to create your WHOOP developer app and run `uvx mcp-whoop auth` once. If you installed with pipx, use `whoop-mcp auth` instead and check the [launcher requirements](README.md#one-command).

To try sample data, skip both WHOOP steps and follow the [demo instructions](../demo.md).

## One-click install

1. Install [uv](https://docs.astral.sh/uv/) if you don't have it. The extension runs through `uv`, which installs Python and the dependencies on first start, so that start can take a minute.
2. Download the `.mcpb` file from the [latest release](https://github.com/workblock100/whoop-mcp/releases/latest). If the release has no `.mcpb` file yet, use the manual setup below.
3. Double-click the file, drag it into the Claude Desktop window, or go to **Settings > Extensions > Advanced settings > Install Extension…** and pick it.
4. Review the details and click **Install**. You can leave **WHOOP Client ID** and **WHOOP Client Secret** empty, because the sign-in step already saved them.

The extension can't do the WHOOP sign-in itself, which is why the sign-in step comes first. If a tool says WHOOP is not connected, repeat the sign-in command above in a terminal. If the extension fails on its very first start, restart Claude Desktop once: uv may still have been installing dependencies.

## Manual setup

### 1. Open the config file

Open Claude Desktop's Settings from the Claude menu in your system menu bar (not the settings inside the chat window). Go to **Developer** and click **Edit Config**. This creates the file if it does not exist yet.

If your version shows a different layout, open the file directly:

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`. Microsoft Store installations may use a separate copy. See [One command](README.md#one-command) in the client setup guides.

### 2. Add the server

If the file is empty, paste this. If it already has an `mcpServers` object, add only the `whoop` entry inside it.

```json
{
  "mcpServers": {
    "whoop": {
      "command": "uvx",
      "args": ["mcp-whoop"]
    }
  }
}
```

### 3. Restart

Quit Claude Desktop completely, then open it again. Closing the window is not enough.

## Check it

Click the "Add files, connectors, and more" button at the bottom left of the message box. Hover over **Connectors**, click **Manage connectors**, and look for `whoop` and its tools. The extension also appears under **Settings > Extensions**.

## If it does not show up

- Check that the file is valid JSON. A missing comma or brace is the usual cause.
- Read the logs. On macOS they are in `~/Library/Logs/Claude`. `mcp.log` covers connections, and `mcp-server-whoop.log` holds this server's own output. On Windows, the MCP docs list `%APPDATA%\Claude\logs` and Anthropic's help center lists `%LOCALAPPDATA%\Claude\logs`, so check both.
- If a log says `uvx` was not found, replace `"uvx"` with its full path. Find it with `which uvx` (macOS) or `where.exe uvx` (Windows).
- Run this in a terminal to check credentials and tokens:

  ```bash
  uvx mcp-whoop doctor
  ```

Source: https://modelcontextprotocol.io/docs/develop/connect-local-servers (checked Dec 2026)
Source: https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop (checked Dec 2026)
Source: https://claude.com/docs/connectors/building/mcpb (checked Dec 2026)
Source: https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md (manifest 0.4, `uv` server type; checked Dec 2026)
