# Codex (CLI and IDE extension)

Codex stores MCP servers in `~/.codex/config.toml`. The Codex CLI, the Codex IDE extension and the ChatGPT desktop app share that file, so you set this up once.

## Before you start

Do steps 1 and 2 of the [Quickstart](../../README.md#quickstart-about-5-minutes): create your WHOOP developer app and run `whoop-mcp auth` once.

## Option 1: one command

```bash
codex mcp add whoop -- uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp
```

Everything after `--` is the command Codex runs to start the server. Codex writes the entry to `~/.codex/config.toml`.

## Option 2: edit config.toml

Add this table to `~/.codex/config.toml`:

```toml
[mcp_servers.whoop]
command = "uvx"
args = ["--from", "git+https://github.com/workblock100/whoop-mcp", "whoop-mcp"]
```

To use it in one project only, put the same table in `.codex/config.toml` inside that project. Codex reads project config only for trusted projects.

## Check it

```bash
codex mcp list
```

`whoop` should be in the list. Then ask something like "What did today look like so far?"

## If it does not start

- The first launch downloads and builds the package, which can take a while. Codex waits 10 seconds by default. To give it longer, add `startup_timeout_sec = 30` under `[mcp_servers.whoop]`.
- Run the same command with `doctor` at the end in a terminal to check credentials and tokens:

  ```bash
  uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp doctor
  ```

- To turn the server off without deleting it, add `enabled = false` under `[mcp_servers.whoop]`.

Source: https://learn.chatgpt.com/docs/extend/mcp (checked Dec 2026). The old address, https://developers.openai.com/codex/mcp, redirects there.
