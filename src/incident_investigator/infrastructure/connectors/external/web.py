"""Gated web search through the official Firecrawl MCP server, using MAF's MCP tool.

Used only when an agent hits an error it cannot resolve from general knowledge. Each call must
state the unknown it resolves, runs are capped (default 2 searches), results are cached and, in
record/replay mode, stored so eval runs never touch the network twice for the same query.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from agent_framework import MCPStreamableHTTPTool

from incident_investigator.config import LlmMode
from incident_investigator.domain.evidence import ErrorKind, Evidence, SourceKind, ToolResult
from incident_investigator.infrastructure.connectors.base import Connector, PermanentError


class WebSearchConnector(Connector):
    name = "firecrawl"
    category = "external/web"
    kind = SourceKind.WEB
    tags = ("web", "library errors", "issue trackers", "changelogs")

    def __init__(self, *args, mcp_url: str | None, max_searches: int, mode: LlmMode, store_dir: Path,
                 **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.mcp_url = mcp_url
        self.max_searches = max_searches
        self.mode = mode
        self.store_dir = store_dir
        self.searches = 0

    async def search_error(self, error: str, library: str, resolves: str) -> ToolResult:
        args = {"error": error, "library": library, "resolves": resolves}

        async def fetch() -> Evidence | None:
            if len((resolves or "").strip()) < 10:
                raise PermanentError(ErrorKind.INVALID_REQUEST,
                                     "State the specific unknown this search resolves before searching.")
            query = f'"{error.strip()[:160]}" {library}'.strip()
            results = await self._search(query)
            if not results:
                return None
            lines = [f"{r.get('title', '')} <{r.get('url', '')}>: {r.get('description', '')[:240]}" for r in results]
            return self.evidence(query={"q": query}, summary="\n".join(lines), records=results)

        return await self.run("search_error", args, fetch)

    async def _search(self, query: str) -> list[dict[str, Any]]:
        key = hashlib.sha256(query.encode()).hexdigest()[:16]
        stored = self.store_dir / f"web-{key}.json"
        if self.mode == "replay":
            if not stored.exists():
                raise PermanentError(ErrorKind.UNAVAILABLE, "no recorded web result for this query (replay mode)")
            return json.loads(stored.read_text())
        if self.mcp_url is None:
            raise PermanentError(ErrorKind.UNAVAILABLE, "web search is not configured (FIRECRAWL_API_KEY unset)")
        if self.searches >= self.max_searches:
            raise PermanentError(ErrorKind.BUDGET_EXHAUSTED,
                                 f"web search budget used ({self.max_searches} per run); rely on other evidence")
        self.searches += 1
        try:
            async with MCPStreamableHTTPTool(name="firecrawl", url=self.mcp_url, allowed_tools=["firecrawl_search"],
                                             load_prompts=False) as web:
                contents = await web.call_tool("firecrawl_search", query=query, limit=3)
        except Exception as exc:  # the MCP client raises several transport-specific types
            raise PermanentError(ErrorKind.UNAVAILABLE, f"web search failed: {type(exc).__name__}") from exc
        results = _parse(contents)
        if self.mode == "record":
            self.store_dir.mkdir(parents=True, exist_ok=True)
            stored.write_text(json.dumps(results))
        return results


def _parse(contents: list[Any]) -> list[dict[str, Any]]:
    for c in contents:
        text = c.text if getattr(c, "text", None) else json.dumps(c.to_dict(), default=str)
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            continue
        web = (data.get("data") or {}).get("web") if isinstance(data, dict) else None
        if web:
            return [{"url": r.get("url"), "title": r.get("title"), "description": r.get("description")}
                    for r in web[:3]]
    return []
