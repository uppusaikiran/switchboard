"""Serve the switchboard as an A2A agent (protocol 1.0, JSON-RPC, with 0.3 compatibility).

Other agents discover it at /.well-known/agent-card.json and send it messages; every
message is answered by the operator agent.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from a2a.helpers import get_message_text, new_text_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from starlette.applications import Starlette

from switchboard import __version__
from switchboard.agent import Responder, Switchboard
from switchboard.domains import DOMAINS


class SwitchboardExecutor(AgentExecutor):
    def __init__(self, responder: Callable[[], Responder | None]) -> None:
        self._responder = responder

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        responder = self._responder()
        if responder is None:
            raise RuntimeError("switchboard is not started")
        prompt = get_message_text(context.message).strip() if context.message else ""
        reply = await responder.ask(prompt) if prompt else "Send a request in a text part."
        await event_queue.enqueue_event(
            new_text_message(reply, context_id=context.context_id, task_id=context.task_id)
        )

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError("requests are answered in one step and cannot be canceled")


def agent_card(url: str, domains: list[str]) -> AgentCard:
    return AgentCard(
        name="switchboard",
        description="An operations switchboard: routes requests to order, ticket, workflow "
        "and cloud desks, each backed by its own MCP server.",
        version=__version__,
        supported_interfaces=[
            AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="1.0")
        ],
        capabilities=AgentCapabilities(streaming=False),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[
            AgentSkill(
                id=d.name,
                name=d.title,
                description=d.summary,
                tags=[d.name, "operations"],
                examples=list(d.examples),
            )
            for d in (DOMAINS[name] for name in domains)
        ],
    )


def build_app(
    url: str, domains: list[str] | None = None, responder: Responder | None = None
) -> Starlette:
    """The A2A app. Pass `responder` to answer without starting real desks (tests, demos)."""
    domains = domains or list(DOMAINS)
    card = agent_card(url, domains)
    state: dict[str, Responder | None] = {"responder": responder}

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        if responder is not None:
            yield
            return
        async with Switchboard(domains) as board:
            state["responder"] = board
            yield
            state["responder"] = None

    handler = DefaultRequestHandler(
        agent_executor=SwitchboardExecutor(lambda: state["responder"]),
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    routes = create_agent_card_routes(card) + create_jsonrpc_routes(
        handler, rpc_url="/", enable_v0_3_compat=True
    )
    return Starlette(routes=routes, lifespan=lifespan)
