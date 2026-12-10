"""The MCP SDK's server side, imported here and nowhere else, so whoop-mcp runs on mcp 1.x and 2.x.

mcp 2.x renamed FastMCP to MCPServer (in mcp.server.mcpserver) and changed two things clients
see. Every whoop-mcp server is a Server from this module, which keeps both as 1.x has them:

- Tool errors. 1.x sends the model the text of any exception a tool raises, after "Error
  executing tool <name>: ". 2.x does that only for ToolError: any other exception is a crash, and
  the model reads "Error executing tool <name>" alone. Server raises a tool's ValueError or
  WhoopAuthError again as a ToolError with the same text, so the model still reads the range a
  tool takes or the hint to sign in again. A pydantic ValidationError, also a ValueError, means a
  result that doesn't fit its model: a bug, so it stays a crash.
- Output schemas. 1.x lists the outputSchema of a tool that returns a pydantic model as the
  model's model_json_schema(), which schemas.py writes compactly. 2.x builds a larger schema
  without calling it. Server lists the model's model_json_schema() on both.

The two majors also take the server's settings in different places: build a server with
Server(name, **server_kwargs(...)) and its Streamable HTTP app with http_app(...).
"""
from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from typing import Any

from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import Tool
from pydantic import BaseModel, ValidationError
from starlette.applications import Starlette

from . import __version__
from .client import WhoopAuthError

# mypy knows only the installed major, so the other major's imports carry type: ignore comments;
# unused-ignore keeps them quiet when nothing needs ignoring. With 1.x installed, mypy takes
# Server's base class as Any, because the 2.x import it can't resolve comes first.
try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _SDKServer  # type: ignore[import-not-found, unused-ignore]
    from mcp.server.mcpserver.exceptions import ToolError  # type: ignore[import-not-found, unused-ignore]

    MCP_MAJOR = 2
except ModuleNotFoundError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _SDKServer  # type: ignore[attr-defined, no-redef, unused-ignore]
    from mcp.server.fastmcp.exceptions import ToolError  # type: ignore[import-not-found, no-redef, unused-ignore]

    MCP_MAJOR = 1


def _tool_errors(fn: Callable[..., Any]) -> Callable[..., Any]:
    """`fn`, raising its ValueError or WhoopAuthError again as a ToolError with the same text.

    functools.wraps keeps the name, docstring and signature the SDK reads to list the tool, and
    the SDK passes every argument by name."""

    @functools.wraps(fn)
    async def call(**kwargs: Any) -> Any:
        try:
            result = fn(**kwargs)
            if inspect.isawaitable(result):
                result = await result
        except ValidationError:
            raise  # a result that doesn't fit its model: a bug, which stays a crash
        except (ValueError, WhoopAuthError) as exc:
            raise ToolError(str(exc)) from exc
        return result

    return call


class Server(_SDKServer):
    """The SDK's server (FastMCP in mcp 1.x, MCPServer in 2.x), with 1.x's tool error texts and
    output schemas on both majors. Build every whoop-mcp server from this class."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # Tool name -> the outputSchema to list: the model_json_schema() of the model it returns.
        self._output_schemas: dict[str, dict[str, Any]] = {}
        super().__init__(*args, **kwargs)

    def add_tool(
        self, fn: Callable[..., Any], name: str | None = None, *args: Any, **kwargs: Any
    ) -> None:
        # Wrapped here rather than in register_tools, so outside log.trace_tool_calls' wrapper:
        # its log line names the exception the tool raised, not the ToolError.
        super().add_tool(_tool_errors(fn), name, *args, **kwargs)
        returns = inspect.signature(fn, eval_str=True).return_annotation
        if isinstance(returns, type) and issubclass(returns, BaseModel):
            self._output_schemas[name or fn.__name__] = returns.model_json_schema()

    async def list_tools(self) -> list[Tool]:
        """The SDK's tool list, with each tool that returns a model listing its model_json_schema().

        Both majors answer tools/list by calling this method."""
        field = "output_schema" if MCP_MAJOR >= 2 else "outputSchema"
        return [
            tool.model_copy(update={field: self._output_schemas[tool.name]})
            if tool.name in self._output_schemas
            else tool
            for tool in await super().list_tools()
        ]


def server_kwargs(
    instructions: str, transport_security: TransportSecuritySettings | None = None
) -> dict[str, Any]:
    """Server's keyword arguments besides its name.

    mcp 2.x takes the server's version, and reports "" without it (1.x reports the SDK's own).
    1.x takes transport_security here and 2.x in http_app, so pass the same settings to both.
    """
    if MCP_MAJOR >= 2:
        return {"instructions": instructions, "version": __version__}
    return {"instructions": instructions, "transport_security": transport_security}


def http_app(server: Server, transport_security: TransportSecuritySettings) -> Starlette:
    """`server`'s Streamable HTTP app, which checks each request with `transport_security`."""
    if MCP_MAJOR >= 2:
        return server.streamable_http_app(transport_security=transport_security)
    return server.streamable_http_app()  # 1.x has it from server_kwargs
