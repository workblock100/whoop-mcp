# Claude Code

## Before you start

Do steps 1 and 2 of the [Quickstart](../../README.md#quickstart-about-5-minutes): create your WHOOP developer app and run `whoop-mcp auth` once.

## Add the server

```bash
claude mcp add --transport stdio whoop -- uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp
```

The `--` separates Claude Code's own options from the command that starts the server. Everything after it is passed to the server untouched. Put options such as `--scope` before the server name.

## Pick a scope

| Scope | Who and where | Stored in |
|---|---|---|
| `local` (default) | Only you, only the current project | `~/.claude.json` |
| `user` | Only you, all your projects | `~/.claude.json` |
| `project` | Everyone on the project, through version control | `.mcp.json` in the project root |

For a personal health data server, `user` scope is usually the one you want:

```bash
claude mcp add --transport stdio --scope user whoop -- uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp
```

`-s` is the short form of `--scope`.

Use `project` scope only if you mean to share the setup. The entry holds no secrets, but each person still needs their own WHOOP app and their own `whoop-mcp auth`.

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

Source: https://code.claude.com/docs/en/mcp (checked Dec 2026)
