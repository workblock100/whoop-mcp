# Try it in GitHub Codespaces

A codespace gives you this repository in a cloud dev container with the package already installed, the tests ready to run and the [demo-mode](demo.md) server registered in VS Code. Demo mode answers from made-up sample data, so you need no WHOOP account, no WHOOP developer app and no credentials, and the container setup holds none.

This is an independent project, not affiliated with or endorsed by WHOOP, Inc.

## Open a codespace

On the repository page, click **Code**, then **Create codespace on main**. Or open [codespaces.new/workblock100/whoop-mcp](https://codespaces.new/workblock100/whoop-mcp?quickstart=1).

Codespaces usage counts against your GitHub account's included usage; see [GitHub Codespaces billing](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces). Stop or delete the codespace when you're done.

The codespace is built from [`.devcontainer/devcontainer.json`](../.devcontainer/devcontainer.json):

- The Dev Containers Python 3.12 image (`mcr.microsoft.com/devcontainers/python:3-3.12`).
- Node.js (current LTS), which the MCP Inspector needs.
- On create, `python -m pip install --user -r requirements.txt -e '.[dev]'`: the dependency versions CI uses, this package in editable mode, and the check tools from the `dev` extra (mypy and coverage). VS Code connects after this step, so everything is installed by the time the editor opens.

VS Code's Dev Containers extension can use the same file on your own computer: open your clone and run **Dev Containers: Reopen in Container**.

## Run the tests

In the codespace's terminal:

```bash
python -m unittest discover -s tests -v
```

And the other checks CI runs (see [Checks](../CONTRIBUTING.md#checks)):

```bash
python -m mypy
python -m coverage run -m unittest discover -s tests -v
python -m coverage report
```

Use `python -m mypy` rather than plain `mypy`: the image comes with its own `mypy` command, which may not be the version CI pins.

The property tests in `tests_property/` also need Hypothesis (CI pins its version in `.github/workflows/property-tests.yml`):

```bash
python -m pip install --user hypothesis
python -m unittest discover -s tests_property -v
```

## Try the demo server

### With the MCP Inspector

The [MCP Inspector](https://github.com/modelcontextprotocol/inspector)'s CLI mode starts the server, sends one request and prints the result. The first run of `npx` asks before it downloads the Inspector.

List the tools:

```bash
npx @modelcontextprotocol/inspector --cli whoop-mcp demo --method tools/list
```

Call one:

```bash
npx @modelcontextprotocol/inspector --cli whoop-mcp demo --method tools/call --tool-name get_weekly_summary --tool-arg weeks=4
```

This page uses only the CLI mode, which needs no browser tab or forwarded port. For the Inspector's web UI, see its own documentation.

### In VS Code chat

The dev container registers a server named `whoop-demo` that runs `python -m whoop_mcp demo`. It's in the `customizations.vscode.mcp` block of `devcontainer.json`; VS Code writes that to the codespace's remote `mcp.json` when the container is created (open it with **MCP: Open Remote User Configuration**).

1. Make sure your GitHub account has Copilot. Your organization's policy can also turn MCP servers off.
2. Open the Chat view and start an agent session.
3. Ask something that needs WHOOP data, for example: "Give me a week-by-week table of my recovery, sleep and strain for the last two months." Accept any prompt to start or trust the server.
4. Expand the tool call in the conversation to check that a `whoop-demo` tool ran.

The answers describe Demo User, a fictional person, not you. More to ask in [example questions](example-questions.md), and a full recorded exchange in the [sample session](sample-session.md).

If `whoop-demo` doesn't answer, run **MCP: List Servers**, select it, and use **Start Server** or **Show Output**.

Two things about where VS Code reads servers from:

- The entry uses VS Code's editor-managed format (a `servers` object). VS Code's docs say the Copilot harness doesn't read editor-managed files directly, but can forward eligible definitions from them into Copilot sessions. Definitions that use `${input:...}` or `${command:...}` variables aren't eligible; this one uses neither. The Local harness, which VS Code's docs mark deprecated, reads editor-managed files directly.
- The list may also show `whoop`, from the repository's root [`.mcp.json`](../.mcp.json), which the Copilot harness reads directly. That's the server for your own WHOOP account: it starts through `uvx`, which this container doesn't include, and it needs a WHOOP sign-in, so it won't work here. Turn it off with **MCP: List Servers**, `whoop`, **Disable**.

## Your own WHOOP data

The codespace is set up for demo mode only. Don't put WHOOP client secrets or tokens in it. To use your own data, follow the [Quickstart](../README.md#quickstart-about-5-minutes) on your own computer.

## Badge for the README

```markdown
[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/workblock100/whoop-mcp?quickstart=1)
```

`?quickstart=1` makes the link open a "Resume codespace" page, so someone who already has a codespace for the repository can go back to it instead of creating another. GitHub's docs say these links always open the VS Code web client.

Source: https://code.visualstudio.com/docs/agents/reference/mcp-configuration (checked Dec 2026)
Source: https://code.visualstudio.com/docs/agents/run/manage-mcp-servers (checked Dec 2026)
Source: https://containers.dev/implementors/json_reference/ (checked Dec 2026)
Source: https://docs.github.com/en/codespaces/setting-up-your-project-for-codespaces/setting-up-your-repository/facilitating-quick-creation-and-resumption-of-codespaces (checked Dec 2026)
Source: https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md (checked Dec 2026)
