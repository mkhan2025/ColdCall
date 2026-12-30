"""Agent plumbing tests. These never call the Claude API, so they cost nothing."""

import pytest
from mcp import Client

from cold_case.agent import to_claude_tools
from cold_case.server import mcp

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_every_server_tool_converts_to_a_claude_tool():
    async with Client(mcp) as client:
        tools = to_claude_tools((await client.list_tools()).tools)

    assert sorted(t["name"] for t in tools) == ["building_history", "check_log", "draft_notice"]
    for tool in tools:
        assert set(tool) == {"name", "description", "input_schema"}
        assert tool["input_schema"]["type"] == "object"
