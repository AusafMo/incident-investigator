"""P0 spike (live, one Firecrawl call): the official Firecrawl MCP server through MAF's MCP tool."""

import json

import pytest
from agent_framework import MCPStreamableHTTPTool

from incident_investigator.config import Settings

pytestmark = pytest.mark.live


async def test_firecrawl_search_through_mcp(tmp_path_factory):
    settings = Settings()
    if not settings.web_search_enabled:
        pytest.skip("FIRECRAWL_API_KEY not set")
    url = settings.firecrawl_mcp_url.format(api_key=settings.firecrawl_api_key.get_secret_value())
    async with MCPStreamableHTTPTool(name="firecrawl", url=url, allowed_tools=["firecrawl_search"],
                                     load_prompts=False) as web:
        assert [f.name for f in web.functions] == ["firecrawl_search"]
        result = await web.call_tool(
            "firecrawl_search",
            query='"ArrowInvalid: Could not convert" "with type str: tried to convert to double"',
            limit=2,
        )
    text = "\n".join(c.text if c.text else json.dumps(c.to_dict(), default=str) for c in result)
    (tmp_path_factory.getbasetemp() / "firecrawl_result.txt").write_text(text)
    assert "http" in text, text[:300]
    print("firecrawl result head:", text[:400].replace("\n", " "))
