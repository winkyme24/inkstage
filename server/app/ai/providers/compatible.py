from collections.abc import AsyncGenerator
from typing import Any

import httpx
from openai import AsyncOpenAI

from app.ai.errors import (
    ContentRefused,
    InvalidRequest,
    MalformedResponse,
    NotSupported,
)
from app.ai.providers.http import (
    event_error,
    http_client,
    map_sdk_failures,
    mapping,
    openai_usage,
    request_id,
    response_object,
    sse_json,
)
from app.ai.types import (
    ProviderCredential,
    StopReason,
    TextDelta,
    TextRequest,
    TextResult,
)
from app.core.config import Settings


def payload(request: TextRequest, credential: ProviderCredential) -> dict[str, Any]:
    if request.json_schema is not None:
        raise NotSupported()
    messages = [
        {"role": item.role, "content": item.content} for item in request.messages
    ]
    if system := request.system_block():
        messages.insert(0, {"role": "system", "content": system.content})
    params: dict[str, Any] = {
        "model": credential.model,
        "max_tokens": request.max_tokens,
        "messages": messages,
    }
    if request.temperature is not None:
        params["temperature"] = request.temperature
    if request.stop is not None:
        params["stop"] = request.stop
    return params


def finish(value: object, requested_stop: bool) -> StopReason:
    if value == "content_filter":
        raise ContentRefused()
    if value == "length":
        return "max_tokens"
    if value != "stop":
        raise MalformedResponse()
    # Chat Completions combines natural endings and supplied stop strings.
    return "stop" if requested_stop else "end"


class CompatibleAdapter:
    supports_json_schema = False

    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.settings = settings
        self.transport = transport

    async def http(self, credential: ProviderCredential) -> httpx.AsyncClient:
        if credential.base_url is None:
            raise InvalidRequest()
        return await http_client(self.settings, credential.base_url, self.transport)

    def client(
        self, credential: ProviderCredential, http: httpx.AsyncClient
    ) -> AsyncOpenAI:
        return AsyncOpenAI(
            api_key=credential.key,
            base_url=credential.base_url,
            max_retries=0,
            timeout=self.settings.ai_timeout_seconds,
            http_client=http,
        )

    async def generate_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        credential.request_started = False
        with map_sdk_failures(
            credential, through_proxy=self.settings.outbound_proxy is not None
        ):
            async with await self.http(credential) as http:
                params = payload(request, credential)
                client = self.client(credential, http)
                credential.request_started = True
                async with client.chat.completions.with_streaming_response.create(
                    **params
                ) as raw:
                    credential.response_started = True
                    credential.request_id = request_id(raw.headers)
                    response = response_object(await raw.json())
                    credential.usage = openai_usage(response.get("usage"), chat=True)
                    choices = response.get("choices") or []
                    error = mapping(response.get("error"))
                    credential.response_completed = not error or bool(choices)
                    if error:
                        raise event_error(
                            error.get("code") or error.get("type"), credential
                        )
                if not choices:
                    raise MalformedResponse()
                choice = choices[0]
                message = mapping(choice.get("message"))
                if message.get("refusal"):
                    raise ContentRefused()
                return TextResult(
                    text=message.get("content") or "",
                    stop_reason=finish(choice.get("finish_reason"), bool(request.stop)),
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
            async with await self.http(credential) as http:
                reason: object = None
                refused = False
                parts: list[str] = []
                params = payload(request, credential)
                client = self.client(credential, http)
                credential.request_started = True
                async with client.chat.completions.with_streaming_response.create(
                    stream=True,
                    stream_options={"include_usage": True},
                    **params,
                ) as raw:
                    credential.response_started = True
                    credential.request_id = request_id(raw.headers)
                    async for event in sse_json(raw.iter_lines(), require_done=True):
                        if event.get("usage") is not None:
                            credential.usage = openai_usage(event["usage"], chat=True)
                            credential.response_completed = True
                        if error := mapping(event.get("error")):
                            raise event_error(
                                error.get("code") or error.get("type"), credential
                            )
                        for choice in event.get("choices") or []:
                            delta = mapping(choice.get("delta"))
                            if any(
                                value for key, value in delta.items() if key != "role"
                            ):
                                credential.response_has_content = True
                            refused = refused or bool(delta.get("refusal"))
                            if choice.get("finish_reason") is not None:
                                reason = choice["finish_reason"]
                                credential.response_completed = True
                            if text := delta.get("content"):
                                parts.append(text)
                                yield TextDelta(text=text)
                if refused:
                    raise ContentRefused()
                yield TextResult(
                    text="".join(parts),
                    stop_reason=finish(reason, bool(request.stop)),
                    usage=credential.usage,
                    provider_request_id=credential.request_id,
                )
