"""The domains switchboard can route to. Each is a standalone MCP server."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module

from mcp.server.mcpserver import MCPServer


@dataclass(frozen=True)
class Domain:
    name: str
    title: str
    summary: str
    examples: tuple[str, ...]

    def build(self) -> MCPServer:
        builder: Callable[[], MCPServer] = import_module(
            f"switchboard.domains.{self.name}"
        ).build_server
        return builder()


DOMAINS: dict[str, Domain] = {
    d.name: d
    for d in (
        Domain(
            "orders",
            "Order desk",
            "Look up, create and advance customer orders.",
            ("What is the status of ORD001?", "Mark ORD002 as delivered"),
        ),
        Domain(
            "tickets",
            "Ticket desk",
            "Search, file, comment on and move Jira-style tickets.",
            ("Show open high-priority bugs", "File a bug: checkout times out"),
        ),
        Domain(
            "workflows",
            "Workflow desk",
            "Start, advance, cancel and retry multi-step business workflows.",
            ("What is WF-1 waiting on?", "Start an onboarding run for Acme"),
        ),
        Domain(
            "ec2",
            "Cloud desk",
            "Launch, list and terminate switchboard-managed EC2 "
            "instances (dry run unless SWITCHBOARD_EC2_LIVE=1).",
            ("Launch one instance called demo", "What instances are running?"),
        ),
    )
}


def get(name: str) -> Domain:
    try:
        return DOMAINS[name]
    except KeyError:
        raise SystemExit(f"unknown domain {name!r}; choose from {', '.join(DOMAINS)}") from None
