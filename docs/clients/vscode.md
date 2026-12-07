# VS Code

MCP servers in VS Code work through Copilot chat. Availability can also depend on your organization's policy.

VS Code uses a different format from the Claude Desktop and Cursor snippet. Its docs describe two formats, and both need `"type": "stdio"`:

- **Copilot config** (current): a top-level `mcpServers` key, in `~/.copilot/mcp-config.json`.
- **Editor-managed config** (for the older Local harness, which the docs call deprecated): a top-level `servers` key, in `.vscode/mcp.json` or your user profile's `mcp.json`.

## Before you start

Do steps 1 and 2 of the [Quickstart](../../README.md#quickstart-about-5-minutes): create your WHOOP developer app and run `whoop-mcp auth` once.

## Option 1: Copilot config

In a chat session that uses the Copilot harness, run **Chat: Open Customizations**, select **MCP Servers**, then **Add Server** > **Global** > **Copilot Global**. Or edit the file yourself: `~/.copilot/mcp-config.json`, or `$COPILOT_HOME/mcp-config.json` if you set `COPILOT_HOME`.

```json
{
  "mcpServers": {
    "whoop": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "git+https://github.com/workblock100/whoop-mcp", "whoop-mcp"],
      "tools": ["*"]
    }
  }
}
```

`"tools": ["*"]` makes all of the server's tools available. Every WHOOP MCP tool is read-only. The docs say this file is shared with other Copilot experiences on the same machine, including Copilot CLI.

## Option 2: editor-managed config

Use this only if you already keep MCP servers in `.vscode/mcp.json` or in your profile `mcp.json` (open it with **MCP: Open User Configuration**).

```json
{
  "servers": {
    "whoop": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "git+https://github.com/workblock100/whoop-mcp", "whoop-mcp"]
    }
  }
}
```

Or add it to your profile config from a terminal:

```bash
code --add-mcp '{"name":"whoop","type":"stdio","command":"uvx","args":["--from","git+https://github.com/workblock100/whoop-mcp","whoop-mcp"]}'
```

## Check it

The docs note that adding a config alone does not confirm the session can use the server. Accept any trust or startup prompts. Then ask a question that needs WHOOP data and expand the tool call in the chat to see that a WHOOP tool ran.

Source: https://code.visualstudio.com/docs/agents/reference/mcp-configuration (checked Dec 2026)
Source: https://code.visualstudio.com/docs/agent-customization/mcp-servers (checked Dec 2026)
