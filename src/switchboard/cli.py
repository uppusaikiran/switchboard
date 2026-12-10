"""Command line: run a desk as an MCP server, serve over A2A, or ask from the shell."""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import os
import sys

from switchboard import __version__
from switchboard.domains import DOMAINS, get

NEEDS_KEY = "set OPENAI_API_KEY: the operator and desk agents run on the OpenAI Agents SDK"


def _domains(value: str | None) -> list[str]:
    if not value:
        return list(DOMAINS)
    names = [v.strip() for v in value.split(",") if v.strip()]
    for name in names:
        get(name)
    return names


def _card_host(host: str) -> str:
    """A wildcard bind address is not reachable as a URL; advertise localhost instead."""
    try:
        return "localhost" if ipaddress.ip_address(host).is_unspecified else host
    except ValueError:
        return host


def cmd_desks(_: argparse.Namespace) -> int:
    async def tools(name: str) -> list[str]:
        return [t.name for t in await get(name).build().list_tools()]

    for name, domain in DOMAINS.items():
        print(f"{name:<10} {domain.summary}")
        print(f"{'':<10} tools: {', '.join(asyncio.run(tools(name)))}")
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    get(args.domain).build().run(
        transport=args.transport,
        **({"host": args.host, "port": args.port} if args.transport != "stdio" else {}),
    )
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    if not os.environ.get("OPENAI_API_KEY"):
        print(NEEDS_KEY, file=sys.stderr)
        return 2
    import uvicorn

    from switchboard.a2a import build_app

    url = args.url or f"http://{_card_host(args.host)}:{args.port}/"
    app = build_app(url, _domains(args.desks))
    print(f"switchboard A2A agent at {url} (card: {url}.well-known/agent-card.json)")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_ask(args: argparse.Namespace) -> int:
    if not os.environ.get("OPENAI_API_KEY"):
        print(NEEDS_KEY, file=sys.stderr)
        return 2
    from switchboard.agent import Switchboard

    async def run() -> str:
        async with Switchboard(_domains(args.desks)) as board:
            return await board.ask(" ".join(args.prompt))

    print(asyncio.run(run()))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="switchboard",
        description="An operations switchboard: specialist agents over MCP, served over A2A.",
    )
    parser.add_argument("--version", action="version", version=f"switchboard {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("desks", help="list desks and their tools").set_defaults(func=cmd_desks)

    mcp = sub.add_parser("mcp", help="run one desk as an MCP server")
    mcp.add_argument("domain", choices=list(DOMAINS))
    mcp.add_argument("--transport", choices=["stdio", "streamable-http", "sse"], default="stdio")
    mcp.add_argument("--host", default="127.0.0.1")
    mcp.add_argument("--port", type=int, default=8000)
    mcp.set_defaults(func=cmd_mcp)

    serve = sub.add_parser("serve", help="serve the switchboard as an A2A agent")
    serve.add_argument("--desks", help="comma-separated desks (default: all)")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=10000)
    serve.add_argument("--url", help="public URL for the agent card (default: from host/port)")
    serve.set_defaults(func=cmd_serve)

    ask = sub.add_parser("ask", help="ask the switchboard once and print the answer")
    ask.add_argument("prompt", nargs="+")
    ask.add_argument("--desks", help="comma-separated desks (default: all)")
    ask.set_defaults(func=cmd_ask)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
