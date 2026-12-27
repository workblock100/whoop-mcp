# VS Code

MCP servers in VS Code work through Copilot chat. Availability can also depend on your organization's policy.

VS Code uses a different format from the Claude Desktop and Cursor snippet. Its docs describe two formats, and both need `"type": "stdio"`:

- **Copilot config** (current): a top-level `mcpServers` key, in `~/.copilot/mcp-config.json`.
- **Editor-managed config** (for the older Local harness, which the docs call deprecated): a top-level `servers` key, in `.vscode/mcp.json` or your user profile's `mcp.json`.

## Before you start

To use your own WHOOP data, first follow steps 1 and 2 of the [Quickstart](../../README.md#quickstart-about-5-minutes) to create your WHOOP developer app and run `uvx mcp-whoop auth` once. If you installed with pipx, use `whoop-mcp auth` instead and check the [launcher requirements](README.md#one-command).

For sample data, skip both WHOOP steps. Follow the [Copilot instructions](#option-1-copilot-config) below for `mcp-config.json`. The [setup helper](README.md#one-command) targets the default profile's editor-managed `mcp.json` even with `--demo`.

## One-click install

[Install WHOOP MCP in VS Code](https://vscode.dev/redirect?url=vscode%3Amcp%2Finstall%3F%257B%2522name%2522%253A%2522whoop%2522%252C%2522type%2522%253A%2522stdio%2522%252C%2522command%2522%253A%2522uvx%2522%252C%2522args%2522%253A%255B%2522mcp-whoop%2522%255D%257D)

The link opens VS Code's page for the server, where you review it before installing. The docs don't say which of the two config files below it writes to. It uses the same `uvx mcp-whoop` command as the options below.

## Option 1: Copilot config

In a chat session that uses the Copilot harness, run **Chat: Open Customizations**, select **MCP Servers**, then **Add Server** > **Global** > **Copilot Global**. Or edit the file yourself: `~/.copilot/mcp-config.json`, or `$COPILOT_HOME/mcp-config.json` if you set `COPILOT_HOME`.

For the demo, add a separate `whoop-demo` entry under `mcpServers`. Copy the settings shown for `whoop` below and change `args` to `["mcp-whoop", "demo"]` in the new entry. If you already have a `whoop` entry, disable it in VS Code while trying the demo.

```json
{
  "mcpServers": {
    "whoop": {
      "type": "stdio",
      "command": "uvx",
      "args": ["mcp-whoop"],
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
      "args": ["mcp-whoop"]
    }
  }
}
```

Or add it to your profile config from a terminal:

```bash
code --add-mcp '{"name":"whoop","type":"stdio","command":"uvx","args":["mcp-whoop"]}'
```

## Check it

The docs note that adding a config alone does not confirm the session can use the server. Accept any trust or startup prompts. Then ask a question that needs WHOOP data and expand the tool call in the chat to see that a WHOOP tool ran.

Source: https://code.visualstudio.com/docs/agents/reference/mcp-configuration (checked Dec 2026)
Source: https://code.visualstudio.com/docs/agent-customization/mcp-servers (checked Dec 2026)
Source: https://code.visualstudio.com/api/extension-guides/ai/mcp (install links; checked Dec 2026)
