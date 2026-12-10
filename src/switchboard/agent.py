"""The switchboard: one operator agent that routes each request to specialist desk agents.

Each desk is an OpenAI Agents SDK agent wired to its domain's MCP server, which runs as a
`python -m switchboard mcp <domain>` subprocess over stdio. The operator calls desks as
tools, so one request can touch several desks ("ship ORD004 and file a ticket for it").
"""

from __future__ import annotations

import os
import sys
from contextlib import AsyncExitStack
from typing import Protocol

from switchboard.domains import DOMAINS, Domain

OPERATOR_INSTRUCTIONS = """\
You are the operator of an operations switchboard. Route each request to the right desk
tool and combine what the desks return into one short, plain answer. Use several desks
when a request spans them. Never invent IDs, statuses or results: report what the desks
say, including their errors. If no desk fits, say what the switchboard can do instead."""

DESK_INSTRUCTIONS = """\
You run the {title}: {summary} Use your tools for every fact and every change. When a tool
returns an error, report it as is; do not retry with guessed values."""


class Responder(Protocol):
    async def ask(self, prompt: str) -> str: ...


class Switchboard:
    """Async context manager: starts desk MCP servers on enter, stops them on exit."""

    def __init__(self, domains: list[str] | None = None, model: str | None = None) -> None:
        self.domains: list[Domain] = [DOMAINS[d] for d in (domains or list(DOMAINS))]
        self.model = model or os.environ.get("SWITCHBOARD_MODEL") or None
        self._stack = AsyncExitStack()
        self._operator = None

    async def __aenter__(self) -> Switchboard:
        from agents import Agent
        from agents.mcp import MCPServerStdio

        desks = []
        for domain in self.domains:
            server = MCPServerStdio(
                name=f"switchboard-{domain.name}",
                params={
                    "command": sys.executable,
                    "args": ["-m", "switchboard", "mcp", domain.name],
                    "env": dict(os.environ),
                },
                cache_tools_list=True,
                client_session_timeout_seconds=30,
            )
            await self._stack.enter_async_context(server)
            desk = Agent(
                name=domain.title,
                instructions=DESK_INSTRUCTIONS.format(title=domain.title, summary=domain.summary),
                mcp_servers=[server],
                **({"model": self.model} if self.model else {}),
            )
            desks.append(
                desk.as_tool(tool_name=f"{domain.name}_desk", tool_description=domain.summary)
            )
        self._operator = Agent(
            name="Operator",
            instructions=OPERATOR_INSTRUCTIONS,
            tools=desks,
            **({"model": self.model} if self.model else {}),
        )
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._stack.aclose()
        self._operator = None

    async def ask(self, prompt: str) -> str:
        from agents import Runner

        if self._operator is None:
            raise RuntimeError("use 'async with Switchboard(...)' before ask()")
        result = await Runner.run(self._operator, prompt)
        return str(result.final_output)
