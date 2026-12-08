"""One connection to an MCP server, used by connectors (never handed to agents as tools).

Connections go through MAF's MCP tool classes, which own the session lifecycle and reconnect after a lost
session: `MCPStdioTool` launches a server as a subprocess, `MCPStreamableHTTPTool` talks to a running one.
For tests and the simulated data plane, a caller-owned `mcp.Client` connects to an in-process server.

Every call is limited to an allowlist of read-only tool names. Results come back as parsed JSON (or text);
failures are raised as the connector layer's `TransientError` / `PermanentError`, so MCP calls get the
same retries, circuit breaker and error envelope as HTTP calls.
"""

import asyncio
import contextlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from agent_framework import MCPStdioTool, MCPStreamableHTTPTool
from agent_framework.exceptions import ToolException

from incident_investigator.domain.evidence import ErrorKind
from incident_investigator.infrastructure.connectors.base import PermanentError, TransientError

Transport = Literal["stdio", "streamable-http", "memory"]


@dataclass(frozen=True)
class McpServerConfig:
    """How to reach one MCP server. `headers` and `env` may hold credentials: never log them."""

    name: str
    transport: Transport
    tools: frozenset[str]
    command: str | None = None
    args: tuple[str, ...] = ()
    env: dict[str, str] | None = field(default=None, repr=False)
    url: str | None = None
    headers: dict[str, str] | None = field(default=None, repr=False)
    server: Any = field(default=None, repr=False)  # an in-process MCPServer (transport "memory")
    timeout: float = 30.0


def _raw(result: Any) -> str:
    """Keep both result forms: some servers put a different (flatter) shape in structuredContent."""
    text = "\n".join(c.text for c in result.content if getattr(c, "text", None))
    return json.dumps({"structured": result.structured_content, "text": text})


_STATUS = re.compile(r"\bstatus(?: code)?:? (\d{3})\b")


def classify(message: str) -> TransientError | PermanentError:
    """Map an MCP tool error (or transport failure) to the connector error taxonomy."""
    low = message.lower()
    m = _STATUS.search(low)
    status = int(m.group(1)) if m else None
    detail = message[:300]
    if status == 429 or "rate limit" in low or "too many requests" in low:
        return TransientError(ErrorKind.RATE_LIMITED, detail)
    if status == 504 or "timeout" in low or "timed out" in low or "deadline exceeded" in low:
        return TransientError(ErrorKind.TIMEOUT, detail)
    if (status is not None and status >= 500) or any(w in low for w in (
            "unavailable", "connection refused", "connection lost", "connection reset", "failed to connect",
            "failed to create mcp session", "not connected")):
        return TransientError(ErrorKind.UNAVAILABLE, detail)
    return PermanentError(ErrorKind.INVALID_REQUEST, detail)


class McpSource:
    def __init__(self, config: McpServerConfig) -> None:
        self.config = config
        self._tool: Any = None
        self._stack = contextlib.AsyncExitStack()
        self._lock = asyncio.Lock()

    @property
    def name(self) -> str:
        return self.config.name

    def _build(self) -> Any:
        c = self.config
        common = {"name": c.name, "allowed_tools": sorted(c.tools), "load_prompts": False, "parse_tool_results": _raw}
        if c.transport == "stdio":
            return MCPStdioTool(command=c.command, args=list(c.args), env=c.env,
                                request_timeout=int(c.timeout), **common)
        if c.transport == "streamable-http":
            return MCPStreamableHTTPTool(url=c.url, static_headers=c.headers, request_timeout=int(c.timeout), **common)
        raise ValueError(f"unknown transport {c.transport!r}")

    async def open(self) -> None:
        """Connect now. Call from the task that will also call `aclose` (required for in-process servers)."""
        async with self._lock:
            if self._tool is not None:
                return
            tool = None
            try:
                if self.config.transport == "memory":
                    from mcp import Client

                    client = await self._stack.enter_async_context(Client(self.config.server))
                    tool = MCPStreamableHTTPTool(name=self.config.name, mcp_client=client, load_prompts=False,
                                                 allowed_tools=sorted(self.config.tools), parse_tool_results=_raw)
                else:
                    tool = self._build()
                await tool.connect()
            except Exception as exc:  # the MCP client raises several transport-specific types
                await self._close(tool)
                raise TransientError(ErrorKind.UNAVAILABLE,
                                     f"{self.config.name} MCP server unreachable: {type(exc).__name__}") from exc
            self._tool = tool

    async def call(self, tool: str, args: dict[str, Any]) -> Any:
        """Call one allowlisted tool. Returns the structured result if the server sent one, else parsed text."""
        if tool not in self.config.tools:
            raise PermanentError(ErrorKind.INVALID_REQUEST, f"{tool} is not an allowed {self.config.name} tool")
        if self._tool is None:
            await self.open()
        try:
            raw = await asyncio.wait_for(self._tool.call_tool(tool, **args), timeout=self.config.timeout)
        except TimeoutError as exc:
            raise TransientError(ErrorKind.TIMEOUT, f"{self.config.name} {tool} timed out") from exc
        except ToolException as exc:
            raise classify(_error_text(str(exc))) from exc
        return _decode(raw if isinstance(raw, str) else json.dumps({"structured": None, "text": str(raw)}))

    async def aclose(self) -> None:
        tool, self._tool = self._tool, None
        await self._close(tool)

    async def _close(self, tool: Any) -> None:
        # The MAF tool first, then the in-process client it borrowed.
        if tool is not None:
            with contextlib.suppress(Exception):
                await tool.close()
        with contextlib.suppress(Exception):
            await self._stack.aclose()
        self._stack = contextlib.AsyncExitStack()


def _error_text(message: str) -> str:
    try:
        return json.loads(message).get("text") or message
    except (ValueError, AttributeError):
        return message


def _decode(raw: str) -> Any:
    body = json.loads(raw)
    if body.get("structured") is not None:
        return body["structured"]
    text = body.get("text") or ""
    try:
        return json.loads(text)
    except ValueError:
        return text


class McpBacked:
    """Mixin for connectors whose upstream is an MCP server: one resilient tool call."""

    source: McpSource

    async def mcp_call(self, tool: str, mcp_tool: str, args: dict[str, Any]) -> Any:
        from incident_investigator.infrastructure.connectors.base import _attempts

        result, attempts = await self.resilient(tool, lambda: self.source.call(mcp_tool, args))  # type: ignore[attr-defined]
        _attempts.set(max(_attempts.get(), attempts))
        return result
