from collections.abc import AsyncGenerator
from typing import Any

import httpx2
from anthropic import AsyncAnthropic

from app.ai.errors import ContentRefused, MalformedResponse, OutcomeUnknown
from app.ai.providers.http import (
    count,
    event_error,
    map_sdk_failures,
    mapping,
    request_id,
    response_object,
    sse_json,
)
from app.ai.providers.schema import plain_schema
from app.ai.types import (
    ProviderCredential,
    StopReason,
    TextBlock,
    TextDelta,
    TextRequest,
    TextResult,
    Usage,
)
from app.core.config import Settings


def usage_from_message(raw: dict[str, Any]) -> Usage | None:
    if not raw:
        return None
    return Usage(
        token_in=count(raw.get("input_tokens")),
        token_out=count(raw.get("output_tokens")),
        token_cache_read=count(raw.get("cache_read_input_tokens", 0)),
        token_cache_write=count(raw.get("cache_creation_input_tokens", 0)),
    )


def stop_reason(value: object) -> StopReason:
    if value == "refusal":
        raise ContentRefused()
    if value in ("max_tokens", "model_context_window_exceeded"):
        return "max_tokens"
    if value == "stop_sequence":
        return "stop"
    if value == "end_turn":
        return "end"
    raise MalformedResponse()


def block(value: TextBlock) -> dict[str, Any]:
    item: dict[str, Any] = {"type": "text", "text": value.content}
    if value.cache:
        item["cache_control"] = {"type": "ephemeral"}
    return item


def payload(request: TextRequest, credential: ProviderCredential) -> dict[str, Any]:
    params: dict[str, Any] = {
        "model": credential.model,
        "max_tokens": request.max_tokens,
        "messages": [
            {"role": item.role, "content": [block(item)]} for item in request.messages
        ],
    }
    if system := request.system_block():
        params["system"] = [block(system)]
    if request.stop is not None:
        params["stop_sequences"] = request.stop
    if request.temperature is not None:
        params["extra_body"] = {"temperature": request.temperature}
    if request.json_schema is not None:
        params["output_config"] = {
            "format": {
                "type": "json_schema",
                "schema": plain_schema(request.json_schema),
            }
        }
    return params


class ClaudeAdapter:
    supports_json_schema = True

    def __init__(
        self, settings: Settings, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        self.settings = settings
        self.transport = transport

    def http(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=self.transport,
            proxy=str(self.settings.outbound_proxy)
            if self.settings.outbound_proxy is not None and self.transport is None
            else None,
            timeout=self.settings.ai_timeout_seconds,
            follow_redirects=False,
            trust_env=False,
        )

    async def generate_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        credential.request_started = False
        with map_sdk_failures(
            credential, through_proxy=self.settings.outbound_proxy is not None
        ):
            async with self.http() as http:
                client = AsyncAnthropic(
                    api_key=credential.key,
                    base_url="https://api.anthropic.com",
                    max_retries=0,
                    timeout=self.settings.ai_timeout_seconds,
                    http_client=http,
                )
                params = payload(request, credential)
                credential.request_started = True
                async with client.messages.with_streaming_response.create(
                    **params
                ) as raw:
                    credential.response_started = True
                    credential.request_id = request_id(raw.headers)
                    message = response_object(await raw.json())
                    credential.usage = usage_from_message(mapping(message.get("usage")))
                    credential.response_completed = message.get(
                        "type"
                    ) != "error" or bool(message.get("content"))
                    if message.get("type") == "error":
                        raise event_error(
                            mapping(message.get("error")).get("type"), credential
                        )
                return TextResult(
                    text="".join(
                        block["text"]
                        for block in message.get("content", [])
                        if block.get("type") == "text"
                    ),
                    stop_reason=stop_reason(message.get("stop_reason")),
                    usage=credential.usage,
                    provider_request_id=credential.request_id,
                )

    async def stream_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> AsyncGenerator[TextDelta | TextResult, None]:
        credential.request_started = False
        with map_sdk_failures(
            credential, through_proxy=self.settings.outbound_proxy is not None
        ):
            async with self.http() as http:
                client = AsyncAnthropic(
                    api_key=credential.key,
                    base_url="https://api.anthropic.com",
                    max_retries=0,
                    timeout=self.settings.ai_timeout_seconds,
                    http_client=http,
                )
                parts: list[str] = []
                usage: dict[str, Any] = {}
                reason: object = None
                params = payload(request, credential)
                credential.request_started = True
                async with client.messages.with_streaming_response.create(
                    stream=True, **params
                ) as raw:
                    credential.response_started = True
                    credential.request_id = request_id(raw.headers)
                    async for event in sse_json(raw.iter_lines()):
                        kind = event.get("type")
                        if kind == "message_start":
                            usage.update(
                                mapping(mapping(event.get("message")).get("usage"))
                            )
                            # The initial output count is provisional.
                            usage.pop("output_tokens", None)
                        elif kind == "message_delta":
                            usage.update(mapping(event.get("usage")))
                            reason = mapping(event.get("delta")).get("stop_reason")
                            credential.response_completed |= reason is not None
                            if reason is None:
                                usage.pop("output_tokens", None)
                        elif kind == "content_block_delta":
                            credential.response_has_content = True
                            delta = mapping(event.get("delta"))
                            if delta.get("type") == "text_delta":
                                text = delta["text"]
                                parts.append(text)
                                if text:
                                    yield TextDelta(text=text)
                        elif kind == "error":
                            raise event_error(
                                mapping(event.get("error")).get("type"), credential
                            )
                        elif kind == "message_stop":
                            credential.response_completed = True
                            credential.usage = usage_from_message(usage)
                            yield TextResult(
                                text="".join(parts),
                                stop_reason=stop_reason(reason),
                                usage=credential.usage,
                                provider_request_id=credential.request_id,
                            )
                            return
                        credential.usage = usage_from_message(usage)
                raise OutcomeUnknown()
