from switchboard.cli import main


def test_desks_lists_every_tool(capsys):
    assert main(["desks"]) == 0
    out = capsys.readouterr().out
    for tool in ("get_order", "search_issues", "start_run", "terminate_instance"):
        assert tool in out


def test_ask_and_serve_need_a_key(monkeypatch, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert main(["ask", "hello"]) == 2
    assert main(["serve"]) == 2
    assert "OPENAI_API_KEY" in capsys.readouterr().err


def test_switchboard_wires_desks_without_calling_a_model(monkeypatch):
    """Starting the switchboard spawns every desk's MCP server and builds the agents."""
    import asyncio

    from switchboard.agent import Switchboard

    async def run():
        async with Switchboard(["orders", "workflows"]) as board:
            return [t.name for t in board._operator.tools]

    assert asyncio.run(run()) == ["orders_desk", "workflows_desk"]
