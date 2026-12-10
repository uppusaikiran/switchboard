"""The desks as real MCP servers: in process, and over stdio the way the agents use them."""

import asyncio
import json
import sys

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from switchboard.domains import DOMAINS


def test_every_desk_exposes_tools_with_descriptions():
    async def check():
        for domain in DOMAINS.values():
            tools = await domain.build().list_tools()
            assert tools, domain.name
            assert all(t.description for t in tools), domain.name

    asyncio.run(check())


def test_domain_errors_reach_the_model():
    async def call():
        return await DOMAINS["orders"].build().call_tool("get_order", {"order_id": "ORD404"})

    with pytest.raises(ToolError, match="order 'ORD404' not found"):
        asyncio.run(call())


def test_read_only_tools_are_annotated():
    async def annotations():
        tools = await DOMAINS["tickets"].build().list_tools()
        return {t.name: bool(t.annotations and t.annotations.read_only_hint) for t in tools}

    flags = asyncio.run(annotations())
    assert flags["search_issues"] and not flags["create_issue"]


def test_stdio_round_trip_through_agents_sdk(isolated_data):
    from agents.mcp import MCPServerStdio

    async def run():
        async with MCPServerStdio(
            params={
                "command": sys.executable,
                "args": ["-m", "switchboard", "mcp", "orders"],
                "env": {"SWITCHBOARD_DATA_DIR": str(isolated_data)},
            },
            client_session_timeout_seconds=30,
        ) as server:
            names = {t.name for t in await server.list_tools()}
            result = await server.call_tool(
                "update_order_status", {"order_id": "ORD004", "status": "Processing"}
            )
            return names, json.loads(result.content[0].text)

    names, order = asyncio.run(run())
    assert {"get_order", "update_order_status"} <= names
    assert order["status"] == "Processing"
