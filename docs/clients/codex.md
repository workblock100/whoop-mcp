# Codex (CLI and IDE extension)

Codex stores MCP servers in `~/.codex/config.toml`. The Codex CLI, the Codex IDE extension and the ChatGPT desktop app share that file, so you set this up once.

There are three ways to add whoop-mcp. Pick one: each starts the same server, named `whoop`.

- [Option 1](#option-1-the-plugin): the Codex plugin, which adds the server and a weekly review skill.
- [Option 2](#option-2-one-command): one command that writes the server to `config.toml`.
- [Option 3](#option-3-edit-configtoml): a table in `config.toml`.

## Before you start

The setup options below are for your own WHOOP data. First follow steps 1 and 2 of the [Quickstart](../../README.md#quickstart-about-5-minutes) to create your WHOOP developer app and run `uvx mcp-whoop auth` once. If you installed with pipx, use `whoop-mcp auth` instead and check the [launcher requirements](README.md#one-command). Using `uvx` for sign-in can speed up the first launch by downloading the package ahead of time.

For sample data, skip both WHOOP steps and see the [demo instructions](../demo.md#codex).

## Option 1: the plugin

This repository is a Codex plugin marketplace with one plugin in it. Add the marketplace, then install the plugin:

```bash
codex plugin marketplace add workblock100/whoop-mcp
codex plugin add whoop-mcp@whoop-mcp
```

The first command clones this repository into Codex's folder as the marketplace `whoop-mcp`. The second installs the plugin `whoop-mcp` from it. You can also type `/plugins` in the Codex CLI and install it there. Start a new session afterwards.

The plugin brings:

- the `whoop` MCP server, started with the same `uvx` command as options 2 and 3 ([mcp.json](../../mcp.json));
- the `whoop-mcp:weekly-review` skill ([SKILL.md](../../skills/weekly-review/SKILL.md)), which tells Codex which three summary tools to call for a weekly review and how to lay it out. Ask for "my weekly WHOOP review".

`codex plugin list` shows the plugin as installed, and `codex plugin remove whoop-mcp@whoop-mcp` uninstalls it.

## Option 2: one command

```bash
codex mcp add whoop -- uvx mcp-whoop
```

Everything after `--` is the command Codex runs to start the server. Codex writes the entry to `~/.codex/config.toml`.

## Option 3: edit config.toml

Add this table to `~/.codex/config.toml`:

```toml
[mcp_servers.whoop]
command = "uvx"
args = ["mcp-whoop"]
```

To use it in one project only, put the same table in `.codex/config.toml` inside that project. Codex reads project config only for trusted projects.

## Check it

```bash
codex mcp list
```

`whoop` should be in the list, whichever option you used. Then ask something like "What did today look like so far?"

If you installed the plugin and also have a `[mcp_servers.whoop]` table from option 2 or 3, Codex starts the server from the table. Remove one of them so you know which one runs.

## If it does not start

- The first launch may need to download the package, which can take a while. Codex waits 30 seconds for a server to start. To give a server from option 2 or 3 longer, add `startup_timeout_sec = 60` under `[mcp_servers.whoop]`. The plugin's server has no such setting. Try running step 2 of the Quickstart with `uvx` ahead of time.
- Run the same command with `doctor` at the end in a terminal to check credentials and tokens:

  ```bash
  uvx mcp-whoop doctor
  ```

- To turn the server off without deleting it, add `enabled = false` under `[mcp_servers.whoop]`. For the plugin's server, put it in this table instead:

  ```toml
  [plugins."whoop-mcp@whoop-mcp".mcp_servers.whoop]
  enabled = false
  ```

Sources, checked Dec 2026:

- MCP servers in Codex: https://learn.chatgpt.com/docs/extend/mcp (the old address, https://developers.openai.com/codex/mcp, redirects there). That page gives 10 seconds as the default start timeout; the Codex CLI waits 30.
- Plugins: https://learn.chatgpt.com/docs/plugins and https://developers.openai.com/codex/plugins/build.
- The `codex` commands and `config.toml` tables on this page are run through the current Codex CLI from npm by the `codex-cli` job in [examples.yml](../../.github/workflows/examples.yml); they were last checked with Codex CLI 0.175.0.
