# Claude Code

## Before you start

The setup options below are for your own WHOOP data. First follow steps 1 and 2 of the [Quickstart](../../README.md#quickstart-about-5-minutes) to create your WHOOP developer app and run `uvx mcp-whoop auth` once. If you installed with pipx, use `whoop-mcp auth` instead and check the [launcher requirements](README.md#one-command).

For sample data, skip both WHOOP steps and see the [demo instructions](../demo.md#claude-code).

## Add the server

```bash
claude mcp add --transport stdio whoop -- uvx mcp-whoop
```

The `--` separates Claude Code's own options from the command that starts the server. Everything after it is passed to the server untouched. Put options such as `--scope` before the server name.

To get the server and a weekly review skill in one step, [install the plugin](#or-install-the-plugin) instead.

## Pick a scope

| Scope | Who and where | Stored in |
|---|---|---|
| `local` (default) | Only you, only the current project | `~/.claude.json` |
| `user` | Only you, all your projects | `~/.claude.json` |
| `project` | Everyone on the project, through version control | `.mcp.json` in the project root |

For a personal health data server, `user` scope is usually the one you want:

```bash
claude mcp add --transport stdio --scope user whoop -- uvx mcp-whoop
```

`-s` is the short form of `--scope`.

Use `project` scope only if you mean to share the setup. The entry holds no secrets, but each person still needs their own WHOOP app and their own sign-in.

## Check it

```bash
claude mcp list
claude mcp get whoop
```

Inside Claude Code, run `/mcp` to see the server's status.

## Remove it

```bash
claude mcp remove whoop
```

If you added it with `--scope user` or `--scope project`, pass the same scope to `remove`.

## Or install the plugin

This repository is also a Claude Code plugin marketplace. Its `whoop-mcp` plugin adds the same `whoop` server and one skill, `/whoop-mcp:weekly-review`, which writes a weekly review from `get_weekly_summary`, `get_sleep_debt` and `get_baseline_check`. The skill only reads, and it repeats your own numbers without health or medical advice.

Do the steps in [Before you start](#before-you-start) first, then, in a Claude Code session:

```text
/plugin marketplace add workblock100/whoop-mcp
/plugin install whoop-mcp@whoop-mcp
```

Or from your shell, in one step (Claude Code v2.1.292 or later):

```bash
claude plugin install whoop-mcp --marketplace workblock100/whoop-mcp
```

The plugin installs at `user` scope, so it works in all your projects. If it doesn't show up in a session that was already open, run `/reload-plugins`.

- **The server** starts with the same command as `claude mcp add` above. It passes `WHOOP_CLIENT_ID` and `WHOOP_CLIENT_SECRET` through from the environment you start Claude Code in. Unless both are set, the server uses the credentials saved during the sign-in step.
- **Tool names** carry the plugin's name: `mcp__plugin_whoop-mcp_whoop__get_today`, for example, in a permission rule.
- **Already added the server with `claude mcp add`?** Claude Code counts a plugin server that runs the same command as a duplicate, and connects once, using your own entry.
- **Check it** with `/plugin` (Installed tab) or `claude plugin details whoop-mcp`. `/mcp` lists the server.
- **Update it** with `claude plugin update whoop-mcp@whoop-mcp`. Auto-update is off by default for marketplaces outside Anthropic's own; turn it on in `/plugin`, Marketplaces tab.
- **Remove it** with `claude plugin uninstall whoop-mcp@whoop-mcp`, and the marketplace with `claude plugin marketplace remove whoop-mcp`.

This is an independent project, not affiliated with or endorsed by WHOOP, Inc.

Sources (checked Dec 2026):

- https://code.claude.com/docs/en/mcp
- https://code.claude.com/docs/en/plugins/install
- https://code.claude.com/docs/en/plugins/manifest-reference
- https://code.claude.com/docs/en/plugins/marketplace-reference
- https://code.claude.com/docs/en/plugins/cli-reference
