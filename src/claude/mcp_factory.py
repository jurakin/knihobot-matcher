import base64
import json
import traceback
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from functools import cached_property, wraps
from typing import Any, ClassVar, cast

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server, tool
from claude_agent_sdk.types import McpSdkServerConfig

type McpBlock = dict[str, Any]
type ToolResult = dict[str, Any]
type ToolFunction = Callable[..., AsyncIterator[McpBlock]]


class Mcp:
    @staticmethod
    def text(value: str) -> McpBlock:
        return {
            "type": "text",
            "text": value,
        }

    @staticmethod
    def json(value: object) -> McpBlock:
        return {
            "type": "text",
            "text": json.dumps(value, ensure_ascii=False),
        }

    @staticmethod
    def image(data: bytes, mime_type: str = "image/webp") -> McpBlock:
        # MCP image block: data + mimeType at the top level (not the Messages API `source` shape)
        return {
            "type": "image",
            "data": base64.b64encode(data).decode("ascii"),
            "mimeType": mime_type,
        }

    @staticmethod
    def from_blocks(*items: McpBlock | Iterable[McpBlock]) -> ToolResult:
        """Builds a tool result. Each argument is a block or an iterable (list, generator, ...) of blocks:

        Mcp.from_blocks(Mcp.text("a"), [Mcp.text("b"), Mcp.text("c")], (Mcp.json(x) for x in xs))
        """
        content: list[McpBlock] = []
        for item in items:
            if isinstance(item, dict):
                content.append(cast(McpBlock, item))
            else:
                content.extend(item)

        return {"content": content}

    @staticmethod
    def from_exception(exception: Exception) -> ToolResult:
        return {
            "content": [Mcp.text(f"This call raised an error: {exception}")],
            "is_error": True,
        }


def safe(handler: ToolFunction) -> Callable[[dict], Awaitable[ToolResult]]:
    """Turns an exception into an error result for Claude, and prints the traceback for us."""

    @wraps(handler)
    async def wrapper(args: dict) -> ToolResult:
        try:
            return Mcp.from_blocks([x async for x in handler(args)])

        except Exception as error:  # noqa: BLE001
            traceback.print_exc()
            return Mcp.from_exception(error)

    return wrapper


def mcp_tool(name: str, description: str, input_schema: type | dict[str, Any]):
    """Marks a method of an McpServer subclass as a tool. Takes the same arguments as the SDK's `tool`."""

    def mark(method: ToolFunction):
        method.__mcp_tool__ = (name, description, input_schema)  # pyright: ignore[reportFunctionMemberAccess]
        return method

    return mark


class McpServer:
    """Base class for an in-process MCP server whose tools are methods, so they can use the instance's state
    (clients, sessions, ...). Subclass it, set `name`, decorate async methods with @mcp_tool, then pass

        mcp_servers={MyServer.name: MyServer(client).config}

    to ClaudeAgentOptions. Tools are wrapped in `safe`: an exception becomes an error result.
    """

    name: ClassVar[str]
    version: ClassVar[str] = "1.0.0"

    def tools(self) -> list[SdkMcpTool[Any]]:
        # look up on the class, so properties (like `config`) aren't evaluated; then bind the marked ones
        return [
            tool(*function.__mcp_tool__)(safe(function.__get__(self)))
            for attribute in dir(type(self))
            if hasattr(function := getattr(type(self), attribute), "__mcp_tool__")
        ]

    @cached_property
    def server(self) -> McpSdkServerConfig:
        return create_sdk_mcp_server(name=self.name, version=self.version, tools=self.tools())
