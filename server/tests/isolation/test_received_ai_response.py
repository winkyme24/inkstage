import json
from collections.abc import AsyncIterator, Callable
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

ResponseCase = Literal["finish", "overflow", "parse", "invalid_count", "valid"]


def received_body(provider: Provider, anomaly: ResponseCase, streamed: bool) -> bytes:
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
    if wire == "compatible":
        frames.append("data: [DONE]\n\n")
    return "".join(frames).encode()


async def configure_credentials(
    client: httpx.AsyncClient,
    account_factory: AccountFactory,
    provider: Provider,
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


def configure_adapters(
    app: FastAPI,
    settings: Settings,
    provider: Provider,
    anthropic_handler: Callable[[httpx2.Request], httpx2.Response],
    openai_handler: Callable[[httpx.Request], httpx.Response],
) -> None:
    api: AiRouter = app.state.ai
    adapter: TextAdapter
    if provider == "anthropic":
        adapter = ClaudeAdapter(settings, httpx2.MockTransport(anthropic_handler))
    else:
        adapter_type = OpenAIAdapter if provider == "openai" else CompatibleAdapter
        adapter = adapter_type(settings, httpx.MockTransport(openai_handler))
    api.adapters = {provider: adapter}
    api.meter.prices = {provider: {"sample": {"token_in": "1", "token_out": "1"}}}


@pytest.mark.parametrize("provider", ["anthropic", "openai", "openai_compatible"])
@pytest.mark.parametrize("streamed", [False, True])
@pytest.mark.parametrize("anomaly", ["finish", "overflow", "parse", "invalid_count"])
async def test_received_anomalies_are_metered_without_failover(
    provider: Provider,
    streamed: bool,
    anomaly: ResponseCase,
    app: FastAPI,
    settings: Settings,
    client: httpx.AsyncClient,
    account_factory: AccountFactory,
) -> None:
    await configure_credentials(client, account_factory, provider)
    requests: list[str] = []
    body = received_body(provider, anomaly, streamed)
    headers = {"content-type": "text/event-stream" if streamed else "application/json"}

    def anthropic_handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request.url.path)
        return httpx2.Response(200, headers=headers, content=body)

    def openai_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        return httpx.Response(200, headers=headers, content=body)

    configure_adapters(app, settings, provider, anthropic_handler, openai_handler)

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


class AnthropicBody(httpx2.AsyncByteStream):
    def __init__(self, prefix: bytes, failure: Exception | None) -> None:
        self.prefix = prefix
        self.failure = failure

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.prefix
        if self.failure is not None:
            raise self.failure


class OpenAIBody(httpx.AsyncByteStream):
    def __init__(self, prefix: bytes, failure: Exception | None) -> None:
        self.prefix = prefix
        self.failure = failure

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.prefix
        if self.failure is not None:
            raise self.failure


@pytest.mark.parametrize("provider", ["anthropic", "openai", "openai_compatible"])
@pytest.mark.parametrize(
    ("streamed", "failure"),
    [
        (streamed, failure)
        for streamed in (False, True)
        for failure in (
            "connect",
            "connect_timeout",
            "pool_timeout",
            "read_timeout",
            "write_timeout",
            "disconnect",
            "connect_after_headers",
        )
    ]
    + [(True, "early_end")],
)
async def test_failover_requires_a_known_transport_outcome(
    provider: Provider,
    streamed: bool,
    failure: str,
    app: FastAPI,
    settings: Settings,
    client: httpx.AsyncClient,
    account_factory: AccountFactory,
) -> None:
    await configure_credentials(client, account_factory, provider)
    recover = failure in ("connect", "connect_timeout", "pool_timeout")
    requests: list[str] = []
    headers = {"content-type": "text/event-stream" if streamed else "application/json"}
    prefix = b'{"usage":' if not streamed else b": connected\n\n"
    if streamed and provider in ("anthropic", "openai_compatible"):
        # A partial usage report must be cleared when the outcome is unknown.
        first_frame = (
            {"type": "message_start", "message": {"usage": {"input_tokens": 6}}}
            if provider == "anthropic"
            else {"choices": [], "usage": {"prompt_tokens": 6}}
        )
        prefix = f"data: {json.dumps(first_frame)}\n\n".encode()

    def anthropic_handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request.url.path)
        if len(requests) > 1:
            return httpx2.Response(
                200, headers=headers, content=received_body(provider, "valid", streamed)
            )
        errors = {
            "connect": httpx2.ConnectError,
            "connect_timeout": httpx2.ConnectTimeout,
            "pool_timeout": httpx2.PoolTimeout,
            "read_timeout": httpx2.ReadTimeout,
            "write_timeout": httpx2.WriteTimeout,
        }
        if failure in errors:
            raise errors[failure]("invented transport diagnostic")
        dropped = (
            httpx2.ConnectError
            if failure == "connect_after_headers"
            else httpx2.ReadError
        )
        stream = AnthropicBody(
            prefix, None if failure == "early_end" else dropped("invented")
        )
        return httpx2.Response(200, headers=headers, stream=stream)

    def openai_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if len(requests) > 1:
            return httpx.Response(
                200, headers=headers, content=received_body(provider, "valid", streamed)
            )
        errors = {
            "connect": httpx.ConnectError,
            "connect_timeout": httpx.ConnectTimeout,
            "pool_timeout": httpx.PoolTimeout,
            "read_timeout": httpx.ReadTimeout,
            "write_timeout": httpx.WriteTimeout,
        }
        if failure in errors:
            raise errors[failure]("invented transport diagnostic")
        dropped = (
            httpx.ConnectError
            if failure == "connect_after_headers"
            else httpx.ReadError
        )
        stream = OpenAIBody(
            prefix, None if failure == "early_end" else dropped("invented")
        )
        return httpx.Response(200, headers=headers, stream=stream)

    configure_adapters(app, settings, provider, anthropic_handler, openai_handler)
    reply = await client.post(
        "/api/playground/generate",
        json={
            "tier": "fast",
            "prompt": "Invented request",
            "max_tokens": 32,
            "stream": streamed,
        },
    )
    if streamed:
        assert reply.status_code == 200
        assert f"event: {'done' if recover else 'error'}" in reply.text
        data = json.loads(reply.text.split("data: ")[-1])
    else:
        assert reply.status_code == (200 if recover else 502), reply.text
        data = reply.json()
    if recover:
        assert data["cost_usd"] == "0.00001"
    else:
        assert data["error"]["code"] == "ai.outcome_unknown"
    assert len(requests) == (2 if recover else 1)
    page = (await client.get("/api/me/usage/actions")).json()
    (action,) = page
    detail = (await client.get(f"/api/me/usage/actions/{action['id']}")).json()
    attempts = detail["calls"]
    assert len(attempts) == len(requests)
    assert attempts[0]["status"] == "error"
    assert not attempts[0]["usage_reported"]
    assert attempts[0]["usage"] == []
    assert attempts[0]["cost_usd"] is None
    if recover:
        assert attempts[1]["status"] == "ok"
    else:
        assert attempts[0]["error_class"] == "OutcomeUnknown"
