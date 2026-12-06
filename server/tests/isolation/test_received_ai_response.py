import json
from typing import Literal

import httpx
import httpx2
import pytest
from fastapi import FastAPI

from app.ai.catalogue import Provider
from app.ai.providers.claude import ClaudeAdapter
from app.ai.providers.compatible import CompatibleAdapter
from app.ai.providers.openai_text import OpenAIAdapter
from app.ai.router import AiRouter
from app.ai.types import TextAdapter
from app.core.config import Settings
from tests.accounts.conftest import AccountFactory
from tests.accounts.test_auth import login
from tests.test_ai_adapters import documented_payload, documented_usage

Anomaly = Literal["finish", "overflow", "parse", "invalid_count"]


def received_body(provider: Provider, anomaly: Anomaly, streamed: bool) -> bytes:
    wire = {
        "anthropic": "claude",
        "openai": "openai",
        "openai_compatible": "compatible",
    }[provider]
    usage = documented_usage(wire, cached=False)
    output_key = "completion_tokens" if wire == "compatible" else "output_tokens"
    if anomaly == "overflow":
        usage[output_key] = 2**63
    elif anomaly == "invalid_count":
        usage[output_key] = "4"
    body = documented_payload(wire, usage)
    reason = "unrecognized" if anomaly == "finish" else "stop"
    if wire == "claude":
        body["stop_reason"] = "end_turn" if reason == "stop" else reason
    elif wire == "openai":
        if anomaly == "finish":
            body["status"] = reason
    else:
        body["choices"][0]["finish_reason"] = reason

    if not streamed:
        if anomaly == "parse":
            if wire == "claude":
                body["content"] = [None]
            elif wire == "openai":
                body["output"] = [None]
            else:
                body["choices"] = [None]
        return json.dumps(body).encode()

    if wire == "claude":
        events = [
            {"type": "message_start", "message": {**body, "content": []}},
            {
                "type": "message_delta",
                "delta": {"stop_reason": body["stop_reason"]},
                "usage": {output_key: usage[output_key]},
            },
            {"type": "message_stop"},
        ]
    elif wire == "openai":
        if anomaly == "parse":
            body["output"] = [None]
        events = [{"type": "response.completed", "response": body}]
    else:
        events = [
            {"choices": [], "usage": usage},
            {"choices": [{"delta": {}, "finish_reason": reason}]},
        ]
    frames = [f"data: {json.dumps(event)}\n\n" for event in events]
    if anomaly == "parse" and wire != "openai":
        frames.insert(2 if wire == "claude" else 1, "data: invalid JSON\n\n")
    return "".join(frames).encode()


@pytest.mark.parametrize("provider", ["anthropic", "openai", "openai_compatible"])
@pytest.mark.parametrize("streamed", [False, True])
@pytest.mark.parametrize("anomaly", ["finish", "overflow", "parse", "invalid_count"])
async def test_received_anomalies_are_metered_without_failover(
    provider: Provider,
    streamed: bool,
    anomaly: Anomaly,
    app: FastAPI,
    settings: Settings,
    client: httpx.AsyncClient,
    account_factory: AccountFactory,
) -> None:
    user = await account_factory()
    await login(client, user.email)
    for priority in (0, 1):
        key = await client.post(
            "/api/me/credentials",
            json={
                "provider": provider,
                "label": f"Sample {priority}",
                "key": "invented-test-key",
                "base_url": "https://8.8.8.8/v1"
                if provider == "openai_compatible"
                else None,
                "tier_models": {"text.fast": "sample"},
                "priority": priority,
            },
        )
        assert key.status_code == 201, key.text

    requests: list[str] = []
    body = received_body(provider, anomaly, streamed)
    headers = {"content-type": "text/event-stream" if streamed else "application/json"}

    def anthropic_handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request.url.path)
        return httpx2.Response(200, headers=headers, content=body)

    def openai_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        return httpx.Response(200, headers=headers, content=body)

    api: AiRouter = app.state.ai
    adapter: TextAdapter
    if provider == "anthropic":
        adapter = ClaudeAdapter(settings, httpx2.MockTransport(anthropic_handler))
    else:
        adapter_type = OpenAIAdapter if provider == "openai" else CompatibleAdapter
        adapter = adapter_type(settings, httpx.MockTransport(openai_handler))
    api.adapters = {provider: adapter}
    api.meter.prices = {provider: {"sample": {"token_in": "1", "token_out": "1"}}}

    reply = await client.post(
        "/api/playground/generate",
        json={
            "tier": "fast",
            "prompt": "Invented test prompt",
            "max_tokens": 32,
            "stream": streamed,
        },
    )
    malformed = anomaly in ("finish", "parse")
    if streamed:
        assert reply.status_code == 200, reply.text
        assert f"event: {'error' if malformed else 'done'}" in reply.text
        data = json.loads(reply.text.split("data: ")[-1])
    else:
        assert reply.status_code == (502 if malformed else 200), reply.text
        data = reply.json()
    if malformed:
        assert data["error"]["code"] == "ai.malformed_response"
    else:
        assert data["stop_reason"] == "end"
        assert data["usage"]["token_in"] == 6
        assert data["usage"]["token_out"] is None
        assert data["cost_usd"] is None

    assert len(requests) == 1
    actions = (await client.get("/api/me/usage/actions")).json()
    assert len(actions) == 1
    assert actions[0]["call_count"] == 1
    detail = (await client.get(f"/api/me/usage/actions/{actions[0]['id']}")).json()
    (attempt,) = detail["calls"]
    assert attempt["attempt"] == 1
    assert attempt["usage_reported"]
    assert attempt["status"] == ("error" if malformed else "ok")
    assert attempt["error_class"] == ("MalformedResponse" if malformed else None)
    quantities = {line["unit"]: line["quantity"] for line in attempt["usage"]}
    assert quantities == (
        {"token_in": 6, "token_out": 4} if malformed else {"token_in": 6}
    )
    assert attempt["cost_usd"] == ("0.00001" if malformed else None)
