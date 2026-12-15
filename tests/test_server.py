"""Smoke tests for the MCP server: does Claude see the right tools?

These talk to the server in memory through a real MCP client, so they test the same
tool list and schemas Claude will see. The tools' logic is tested elsewhere.
"""

import pytest
from mcp import Client

from cold_case.server import mcp

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_server_lists_the_three_tools():
    async with Client(mcp) as client:
        result = await client.list_tools()
    assert sorted(tool.name for tool in result.tools) == [
        "building_history",
        "check_log",
        "draft_notice",
    ]


async def test_every_tool_has_a_description_claude_can_read():
    async with Client(mcp) as client:
        result = await client.list_tools()
    for tool in result.tools:
        assert tool.description and len(tool.description) > 40, tool.name


async def test_check_log_finds_one_cold_reading_through_mcp():
    # One made-up reading: 60°F at 11 PM in December, below the 66°F overnight minimum.
    readings = [{"taken_at": "2026-12-15T23:00:00-06:00", "temp_f": 60}]
    async with Client(mcp) as client:
        result = await client.call_tool("check_log", {"readings": readings})

    assert not result.is_error
    # structured_content is the JSON Claude receives, built from CheckLogResult.
    data = result.structured_content
    assert data["readings_checked"] == 1
    (window,) = data["violations"]
    assert window["required_min_f"] == 66
    assert window["lowest_f"] == 60


async def test_check_log_rejects_a_reading_without_a_timezone():
    # Pydantic's validation reaches Claude as a tool error it can read and fix.
    readings = [{"taken_at": "2026-12-15T23:00:00", "temp_f": 60}]
    async with Client(mcp) as client:
        result = await client.call_tool("check_log", {"readings": readings})

    assert result.is_error
    assert "timezone" in result.content[0].text
