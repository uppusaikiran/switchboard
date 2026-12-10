import asyncio

import httpx

from switchboard.a2a import build_app


class Echo:
    def __init__(self):
        self.prompts = []

    async def ask(self, prompt):
        self.prompts.append(prompt)
        return f"echo: {prompt}"


def _exchange(requests):
    responder = Echo()
    app = build_app("http://agent.test/", ["orders", "tickets"], responder=responder)

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://agent.test") as c:
            return [await request(c) for request in requests]

    return asyncio.run(run()), responder


def test_agent_card_lists_chosen_desks():
    (card,), _ = _exchange([lambda c: c.get("/.well-known/agent-card.json")])
    body = card.json()
    assert body["name"] == "switchboard"
    assert body["supportedInterfaces"][0]["url"] == "http://agent.test/"
    assert [s["id"] for s in body["skills"]] == ["orders", "tickets"]


def test_send_message_v1():
    message = {"messageId": "m1", "role": "ROLE_USER", "parts": [{"text": "status of ORD001?"}]}
    (reply,), responder = _exchange(
        [
            lambda c: c.post(
                "/",
                headers={"A2A-Version": "1.0"},
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "SendMessage",
                    "params": {"message": message},
                },
            )
        ]
    )
    assert reply.json()["result"]["message"]["parts"] == [{"text": "echo: status of ORD001?"}]
    assert responder.prompts == ["status of ORD001?"]


def test_send_message_v03_compat():
    message = {"messageId": "m1", "role": "user", "parts": [{"kind": "text", "text": "hi"}]}
    (reply,), _ = _exchange(
        [
            lambda c: c.post(
                "/",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "message/send",
                    "params": {"message": message},
                },
            )
        ]
    )
    assert reply.json()["result"]["parts"] == [{"kind": "text", "text": "echo: hi"}]
