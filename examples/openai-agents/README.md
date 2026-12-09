# WHOOP MCP with OpenAI's Agents SDK and Responses API

Two ways to use WHOOP MCP from OpenAI's developer tools:

- **Agents SDK, local.** [`weekly_summary.py`](weekly_summary.py) starts `whoop-mcp demo` on your machine with the SDK's `MCPServerStdio` and asks an agent for a weekly summary. Demo mode serves made-up data, so you need no WHOOP account.
- **Responses API, remote.** OpenAI's servers connect to your [hosted mode](../../README.md#hosted-mode-claudeai-web-and-mobile) deployment's Streamable HTTP URL and call its tools themselves.

WHOOP MCP is an independent project, not affiliated with or endorsed by WHOOP, Inc. or OpenAI.

## Agents SDK: a local agent on demo data

You need [uv](https://docs.astral.sh/uv/) and an OpenAI API key. Each run makes paid calls to OpenAI's API on your account.

```bash
export OPENAI_API_KEY=...   # set it in your shell; never put it in a file in this repo
uv run examples/openai-agents/weekly_summary.py              # the last 4 weeks
uv run examples/openai-agents/weekly_summary.py --weeks 8    # 1 to 26 weeks
```

`uv run` installs `openai-agents` and `mcp` from the block at the top of the script for that run. The key comes only from your environment: the SDK reads it there, and the script stops with a message if it is not set. Without uv, run `pip install "openai-agents>=0.26.2,<0.27" "mcp>=1.30,<2"`, then `python examples/openai-agents/weekly_summary.py`.

What it does:

1. `MCPServerStdio` starts `uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp demo` and connects over stdin and stdout. The server gets your environment minus `OPENAI_API_KEY`, which it doesn't need.
2. An `Agent` with that server in `mcp_servers` sees WHOOP MCP's tools. `Runner.run` asks it to call `get_weekly_summary` and compare the weeks.
3. The script prints the agent's answer: a week-by-week table and two sentences. The numbers describe a fictional person, and every tool result says it is sample data.

Notes:

- **First start.** `uvx` downloads and builds the package the first time, which can take longer than a request may wait. The script allows 60 seconds instead of the SDK's default 5, and pins `mcp` below 2 because, per the SDK's docs, that timeout doesn't cover the first connection step with `mcp` 2. To skip the wait, run `uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp --version` once beforehand.
- **Model.** The agent uses the SDK's default model (`gpt-5.6-luna` in openai-agents 0.26.2). To use another, set `OPENAI_DEFAULT_MODEL`, for example `export OPENAI_DEFAULT_MODEL=gpt-6.2-sol`.
- **Tracing.** The SDK uploads a trace of each run to OpenAI's [Traces dashboard](https://platform.openai.com/traces) by default. The script sets `trace_include_sensitive_data=False`, so those traces leave out the model's inputs and outputs and the tool results. To send no traces at all, set `OPENAI_AGENTS_DISABLE_TRACING=1`.
- **Another server command.** Put it after `--`, with the packages above installed. From a clone with the repo's requirements installed: `python examples/openai-agents/weekly_summary.py -- python -m whoop_mcp demo`.
- **Your own data.** Run `whoop-mcp auth` once (see the [Quickstart](../../README.md#quickstart-about-5-minutes)), then pass the command without `demo`: `python examples/openai-agents/weekly_summary.py -- uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp`. Your real WHOOP data then goes to OpenAI's model.

## Responses API: hosted mode as a remote MCP server

The Responses API can use a remote MCP server directly: you add an `mcp` tool with the server's URL to the request, and OpenAI's servers list its tools and call them while they answer. OpenAI's guide describes servers on the public internet that speak Streamable HTTP or HTTP/SSE. Local `whoop-mcp` and `whoop-mcp demo` speak only stdio, so this needs a hosted mode deployment, which serves your real WHOOP account. There is no hosted demo.

1. Deploy hosted mode with [docs/hosted-docker.md](../../docs/hosted-docker.md), or with Fly.io as in the [README](../../README.md#hosted-mode-claudeai-web-and-mobile), and connect WHOOP at `/auth`.
2. Your connector URL is `https://YOUR-HOST/<MCP_SECRET>/mcp`, the same one claude.ai uses. Keep it and your API key in the environment, not in code:

   ```bash
   export OPENAI_API_KEY=...
   export WHOOP_MCP_URL='https://YOUR-HOST/<MCP_SECRET>/mcp'
   ```

3. Send a request (`pip install openai`):

   ```python
   import os

   from openai import OpenAI

   client = OpenAI()  # reads OPENAI_API_KEY
   response = client.responses.create(
       model="gpt-6.2-astra",  # the model OpenAI's MCP guide uses
       tools=[
           {
               "type": "mcp",
               "server_label": "whoop",
               "server_description": "Read-only WHOOP data: recovery, sleep, strain and workouts.",
               "server_url": os.environ["WHOOP_MCP_URL"],
               "allowed_tools": ["get_weekly_summary"],
               "require_approval": "never",
           }
       ],
       input="Give me a week-by-week table of my recovery, sleep and strain for the last 4 weeks.",
   )
   print(response.output_text)
   ```

The response's output also holds an `mcp_list_tools` item with the tools OpenAI imported, and an `mcp_call` item for each tool call with its arguments and result.

Before you use it:

- **The URL is the password.** Hosted mode's secret is part of the URL path, so every request hands it to OpenAI, and OpenAI's servers use it to reach your deployment. OpenAI's Agents SDK docs advise keeping tokens in authorization fields or headers rather than URLs, but hosted mode accepts only the secret path, so the `authorization` field can't take its place. Keep the URL out of code, logs and screenshots, and if it leaks, rotate `MCP_SECRET` as in [docs/hosted-docker.md](../../docs/hosted-docker.md#upgrade-rotate-remove).
- **Your data goes to OpenAI.** Tool results enter the model's context. OpenAI's guide says responses created with `store=true` are logged for 30 days unless your organization has Zero Data Retention.
- **Approvals.** By default the Responses API asks for your approval before each call to a remote MCP server. Every WHOOP MCP tool is read-only and the server is your own, so the example sets `require_approval` to `"never"`. Leave it out to approve each call with `mcp_approval_response` items, as OpenAI's guide shows.
- **Tools.** `allowed_tools` imports only the tools you list. Remove it to give the model all of WHOOP MCP's tools.

From the Agents SDK, the same remote server is a `HostedMCPTool` in the agent's `tools` list, with the same dictionary as its `tool_config`:

```python
import os

from agents import Agent, HostedMCPTool

agent = Agent(
    name="WHOOP weekly summary",
    tools=[
        HostedMCPTool(
            tool_config={
                "type": "mcp",
                "server_label": "whoop",
                "server_url": os.environ["WHOOP_MCP_URL"],
                "require_approval": "never",
            }
        )
    ],
)
```

To make the tool calls from your own process instead of OpenAI's servers, use `MCPServerStreamableHttp(params={"url": os.environ["WHOOP_MCP_URL"]})` in `mcp_servers`.

## Sources

Checked Dec 2026 against openai-agents 0.26.2:

- Agents SDK: [Model context protocol](https://github.com/openai/openai-agents-python/blob/main/docs/mcp.md), [Tracing](https://github.com/openai/openai-agents-python/blob/main/docs/tracing.md), [Models](https://github.com/openai/openai-agents-python/blob/main/docs/models/index.md), and the package's source for `MCPServerStdio`, `RunConfig`, `HostedMCPTool` and the default model.
- OpenAI API: [MCP servers](https://developers.openai.com/api/docs/guides/tools-connectors-mcp) guide.
