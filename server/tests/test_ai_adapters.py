import asyncio
import json
import ssl
from importlib import import_module

import httpcore
import httpcore2
import httpx
import httpx2
import pytest
from pydantic import HttpUrl

from app.ai.errors import (
    AccessDenied,
    AuthFailed,
    ContentRefused,
    InvalidRequest,
    MalformedResponse,
    NotSupported,
    OutcomeUnknown,
    ProviderUnavailable,
    ProxyConnectionFailed,
    ProxyTunnelRefused,
    RateLimited,
)
from app.ai.providers.claude import ClaudeAdapter
from app.ai.providers.compatible import CompatibleAdapter
from app.ai.providers.openai_text import OpenAIAdapter
from app.ai.types import (
    Message,
    ProviderCredential,
    TextBlock,
    TextRequest,
    TextResult,
    Usage,
)
from app.core.config import Settings

TEXT = TextRequest(
    system=TextBlock(content="Invented instructions", cache=True),
    messages=[Message(role="user", content="Invented input", cache=True)],
    max_tokens=32,
)


@pytest.mark.parametrize(
    ("adapter_type", "core", "target"),
    [
        (ClaudeAdapter, httpcore2, "api.anthropic.com"),
        (OpenAIAdapter, httpcore, "api.openai.com"),
        (CompatibleAdapter, httpcore, "sample.example.test"),
    ],
)
@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("failure", ["connect", "proxy", "tls", "provider"])
@pytest.mark.parametrize("stream", [False, True])
async def test_provider_proxy_handshake_and_failures(
    settings, monkeypatch, adapter_type, core, target, scheme, failure, stream
) -> None:
    calls = []
    sent = []
    tls_names = []

    class Connection(core.AsyncMockStream):
        async def write(self, buffer, *_args, **_options) -> None:
            sent.append(buffer)

        async def start_tls(
            self, ssl_context, server_hostname=None, *_args, **_options
        ):
            assert ssl_context.check_hostname
            tls_names.append(server_hostname)
            if failure == "tls" and server_hostname == target:
                try:
                    raise ssl.SSLCertVerificationError()
                except ssl.SSLCertVerificationError as exc:
                    raise core.ConnectError(exc) from exc
            return self

    async def connect(_backend, host, port, **_options):
        calls.append((host, port))
        assert (host, port) == ("proxy.example.test", 7890)
        if failure == "connect":
            raise core.ConnectError("sample transport detail")
        if failure == "proxy":
            return Connection(
                [
                    b"HTTP/1.1 407 Proxy Authentication Required\r\n"
                    b"Content-Length: 0\r\n\r\n"
                ]
            )
        return Connection(
            [
                b"HTTP/1.1 200 Connection Established\r\n\r\n",
                b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 2\r\n\r\n{}",
            ]
        )

    async def reserved_dns(*_args, **_kwargs):
        pytest.fail("Provider DNS must be resolved by the selected proxy")

    monkeypatch.setattr(
        import_module(f"{core.__name__}._backends.auto").AutoBackend,
        "connect_tcp",
        connect,
    )
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", reserved_dns)
    monkeypatch.setenv("HTTPS_PROXY", "http://ignored.example.test:8888")
    monkeypatch.setenv("NO_PROXY", "*")
    settings.outbound_proxy = HttpUrl(f"{scheme}://proxy.example.test:7890")
    credential = ProviderCredential(
        model="sample", key="invented-key", base_url="https://sample.example.test/v1"
    )
    expected = {
        "connect": ProxyConnectionFailed,
        "proxy": ProxyTunnelRefused,
        "tls": ProviderUnavailable,
        "provider": AuthFailed,
    }
    adapter = adapter_type(settings)
    with pytest.raises(expected[failure]) as error:
        if stream:
            async for _ in adapter.stream_text(TEXT, credential):
                pytest.fail("A failed handshake must not yield text")
        else:
            await adapter.generate_text(TEXT, credential)
    assert not str(error.value)
    assert calls == [("proxy.example.test", 7890)]
    assert credential.proxy_reached is (failure != "connect")
    if failure != "connect":
        assert sent[0].startswith(f"CONNECT {target}:443 HTTP/1.1\r\n".encode())
        assert b"invented-key" not in sent[0]
        assert tls_names == (
            (["proxy.example.test"] if scheme == "https" else [])
            + ([target] if failure in {"tls", "provider"} else [])
        )


@pytest.fixture
async def mock_dns(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    async def resolve(host: str, port: int, **options: object) -> list[tuple]:
        calls.append(host)
        address = "8.8.8.8" if len(calls) == 1 else "127.0.0.1"
        return [(2, 1, 6, "", (address, port))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    return calls


def documented_payload(provider: str, raw_usage: dict | None) -> dict:
    if provider == "claude":
        return {
            "id": "msg_sample",
            "type": "message",
            "role": "assistant",
            "model": "sample",
            "content": [{"type": "text", "text": "Sample answer"}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": raw_usage,
        }
    if provider == "openai":
        return {
            "id": "resp_sample",
            "object": "response",
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {
                            "type": "output_text",
                            "text": "Sample answer",
                            "annotations": [],
                        },
                    ],
                }
            ],
            "usage": raw_usage,
        }
    return {
        "id": "chatcmpl-sample",
        "object": "chat.completion",
        "model": "sample",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Sample answer"},
                "finish_reason": "stop",
            }
        ],
        "usage": raw_usage,
    }


def documented_usage(provider: str, cached: bool) -> dict:
    if provider == "claude":
        data = {"input_tokens": 6, "output_tokens": 4}
        if cached:
            data.update(cache_read_input_tokens=3, cache_creation_input_tokens=1)
        return data
    a, b = (
        ("input_tokens", "output_tokens")
        if provider == "openai"
        else ("prompt_tokens", "completion_tokens")
    )
    data = {a: 10 if cached else 6, b: 4, "total_tokens": 14 if cached else 10}
    if cached:
        data[a + "_details"] = {"cached_tokens": 3, "cache_write_tokens": 1}
        data[b + "_details"] = {"reasoning_tokens": 2}
    return data


def documented_stream(provider: str, raw_usage: dict | None) -> bytes:
    if provider == "claude":
        initial = documented_payload(provider, raw_usage)
        initial["content"] = []
        if raw_usage:
            initial["usage"] = {**raw_usage, "output_tokens": 1}
        events = [
            {"type": "message_start", "message": initial},
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "Sample answer"},
            },
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn"},
                "usage": {"output_tokens": 4} if raw_usage else None,
            },
            {"type": "message_stop"},
        ]
    elif provider == "openai":
        events = [
            {"type": "response.output_text.delta", "delta": "Sample answer"},
            {
                "type": "response.completed",
                "response": documented_payload(provider, raw_usage),
            },
        ]
    else:
        events = [
            {
                "choices": [
                    {
                        "index": 0,
                        "delta": {"content": "Sample answer"},
                        "finish_reason": None,
                    }
                ]
            },
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            {"choices": [], "usage": raw_usage},
        ]
    stream = "".join(f"data: {json.dumps(item)}\n\n" for item in events)
    return (stream + ("data: [DONE]\n\n" if provider == "compatible" else "")).encode()


@pytest.mark.parametrize("provider", ["claude", "openai", "compatible"])
@pytest.mark.parametrize("streamed", [False, True])
@pytest.mark.parametrize("report", ["cached", "uncached", "absent"])
async def test_sdk_usage_on_the_wire(
    settings: Settings,
    mock_dns: list[str],
    provider: str,
    streamed: bool,
    report: str,
) -> None:
    raw_usage = (
        documented_usage(provider, report == "cached") if report != "absent" else None
    )
    urls = {
        "claude": "/v1/messages",
        "openai": "/v1/responses",
        "compatible": "/v1/chat/completions",
    }

    def handler(
        request: httpx.Request | httpx2.Request,
    ) -> httpx.Response | httpx2.Response:
        assert request.url.path == urls[provider]
        payload = json.loads(request.content)
        if provider == "claude":
            assert payload["system"][0]["cache_control"] == {"type": "ephemeral"}
            assert payload["messages"][0]["content"][0]["cache_control"] == {
                "type": "ephemeral"
            }
        if provider == "openai":
            assert payload["store"] is False
        if provider == "compatible":
            assert request.url.host == "8.8.8.8"
            assert request.headers["host"] == "sample.example.test"
            assert request.extensions["sni_hostname"] == "sample.example.test"
            if streamed:
                assert payload["stream_options"]["include_usage"] is True
        headers = {"x-request-id": "req_sample"}
        response = httpx2.Response if provider == "claude" else httpx.Response
        if streamed:
            return response(
                200,
                headers={**headers, "content-type": "text/event-stream"},
                content=documented_stream(provider, raw_usage),
            )
        return response(
            200, headers=headers, json=documented_payload(provider, raw_usage)
        )

    if provider == "claude":
        adapter = ClaudeAdapter(settings, httpx2.MockTransport(handler))
    else:
        kind = OpenAIAdapter if provider == "openai" else CompatibleAdapter
        adapter = kind(settings, httpx.MockTransport(handler))
    credential = ProviderCredential(
        "sample",
        "invented-api-key",
        "https://sample.example.test/v1" if provider == "compatible" else None,
    )
    if streamed:
        events = [event async for event in adapter.stream_text(TEXT, credential)]
        assert len(events) == 2
        assert events[0].text == "Sample answer"
        final = events[-1]
        assert isinstance(final, TextResult)
    else:
        final = await adapter.generate_text(TEXT, credential)
    assert final.text == "Sample answer"
    assert final.provider_request_id == "req_sample"
    if report == "absent":
        assert final.usage is None
    elif report == "uncached":
        assert final.usage == Usage(token_in=6, token_out=4)
    else:
        assert final.usage == Usage(
            token_in=6,
            token_out=4,
            token_cache_write=1,
            token_cache_read=3,
            token_reasoning=0 if provider == "claude" else 2,
        )
    assert len(mock_dns) == (1 if provider == "compatible" else 0)


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (301, MalformedResponse),
        (401, AuthFailed),
        (403, AccessDenied),
        (422, InvalidRequest),
        (429, RateLimited),
        (503, ProviderUnavailable),
    ],
)
async def test_sdk_errors_are_safe_and_never_retried(
    settings: Settings,
    status: int,
    error: type[Exception],
) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url)
        return httpx.Response(
            status,
            headers={"Location": "https://elsewhere.example.test/"},
            json={"error": {"message": "Invented secret provider error"}},
        )

    with pytest.raises(error) as captured:
        await OpenAIAdapter(settings, httpx.MockTransport(handler)).generate_text(
            TEXT, ProviderCredential("sample", "invented-key")
        )
    assert len(calls) == 1
    assert "Invented" not in str(captured.value)


@pytest.mark.parametrize(
    ("code", "error"),
    [
        ("authentication_error", AuthFailed),
        ("invalid_api_key", AuthFailed),
        ("permission_error", AccessDenied),
    ],
)
async def test_compatible_stream_auth_error_classification(
    settings: Settings, mock_dns: list[str], code: str, error: type[Exception]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["stream"] is True
        event = json.dumps({"error": {"code": code}})
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=f"data: {event}\n\n".encode(),
        )

    adapter = CompatibleAdapter(settings, httpx.MockTransport(handler))
    credential = ProviderCredential(
        "sample", "invented-key", "https://sample.example.test/v1"
    )
    with pytest.raises(error) as captured:
        async for _ in adapter.stream_text(TEXT, credential):
            pytest.fail("An auth error before text must not yield a stream event")
    assert type(captured.value) is error
    assert mock_dns == ["sample.example.test"]


async def test_openai_refusal_is_classified_after_usage(settings: Settings) -> None:
    response = documented_payload("openai", documented_usage("openai", False))
    response["output"][0]["content"] = [{"type": "refusal", "refusal": "invented"}]
    credential = ProviderCredential("sample", "invented-key")
    with pytest.raises(ContentRefused):
        await OpenAIAdapter(
            settings,
            httpx.MockTransport(lambda request: httpx.Response(200, json=response)),
        ).generate_text(TEXT, credential)
    assert credential.usage == Usage(token_in=6, token_out=4)


async def test_compatible_schema_is_not_silently_ignored(
    settings: Settings,
    mock_dns: list[str],
) -> None:
    def unexpected(request: httpx.Request) -> httpx.Response:
        pytest.fail("Unsupported schema should be rejected before sending")

    with pytest.raises(NotSupported):
        await CompatibleAdapter(
            settings, httpx.MockTransport(unexpected)
        ).generate_text(
            TEXT.model_copy(update={"json_schema": {"type": "object"}}),
            ProviderCredential(
                "sample", "invented-key", "https://sample.example.test/v1"
            ),
        )


@pytest.mark.parametrize("provider", ["claude", "openai"])
async def test_structured_requests_send_shape_without_local_limits(settings, provider):
    schema = {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "minItems": 3,
                "maxItems": 3,
                "items": {"$ref": "#/$defs/Item"},
            }
        },
        "required": ["items"],
        "additionalProperties": False,
        "$defs": {
            "Item": {
                "type": "object",
                "properties": {
                    "format": {"type": "string", "minLength": 1, "maxLength": 280}
                },
                "required": ["format"],
                "additionalProperties": False,
            }
        },
    }

    def handler(request):
        body = json.loads(request.content)
        if provider == "claude":
            sent = body["output_config"]["format"]["schema"]
            response = httpx2.Response
        else:
            sent = body["text"]["format"]["schema"]
            response = httpx.Response
        assert sent["properties"]["items"] == {
            "type": "array",
            "items": {"$ref": "#/$defs/Item"},
        }
        assert sent["$defs"]["Item"] == {
            "type": "object",
            "properties": {"format": {"type": "string"}},
            "required": ["format"],
            "additionalProperties": False,
        }
        assert sent["required"] == ["items"] and sent["additionalProperties"] is False
        return response(200, json=documented_payload(provider, None))

    if provider == "claude":
        adapter = ClaudeAdapter(settings, httpx2.MockTransport(handler))
    else:
        adapter = OpenAIAdapter(settings, httpx.MockTransport(handler))
    await adapter.generate_text(
        TEXT.model_copy(update={"json_schema": schema}),
        ProviderCredential("sample", "invented-key"),
    )
    assert schema["properties"]["items"]["minItems"] == 3


@pytest.mark.parametrize(
    ("wire_error", "expected"),
    [
        (httpx.ConnectError, ProviderUnavailable),
        (httpx.ReadTimeout, OutcomeUnknown),
    ],
)
async def test_openai_network_errors_are_normalized(
    settings: Settings,
    wire_error: type[Exception],
    expected: type[Exception],
) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise wire_error("Invented diagnostic")

    with pytest.raises(expected) as captured:
        await OpenAIAdapter(settings, httpx.MockTransport(fail)).generate_text(
            TEXT, ProviderCredential("sample", "invented-key")
        )
    assert "Invented diagnostic" not in str(captured.value)
