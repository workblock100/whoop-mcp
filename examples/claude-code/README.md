# Claude Code

Claude Code adds MCP servers with a command, not a file you copy. Run `whoop-mcp auth` once first (step 2 of the [Quickstart](../../README.md#quickstart-about-5-minutes)), then:

```bash
claude mcp add --transport stdio --scope user whoop -- uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp
```

- `--scope user` makes the server available in all your projects and stores it in `~/.claude.json`. Leave it out for the default `local` scope (only you, only the current project), or use `--scope project` to write it to `.mcp.json` in the project root and share it through version control.
- `--` separates Claude Code's own options from the command that starts the server. Put options such as `--scope` before the server name.

Check it:

```bash
claude mcp get whoop
```

Inside Claude Code, `/mcp` shows the server's status. To remove it, run `claude mcp remove whoop` with the same `--scope` you added it with.

More detail: [docs/clients/claude-code.md](../../docs/clients/claude-code.md). Source: https://code.claude.com/docs/en/mcp (checked Dec 2026)
