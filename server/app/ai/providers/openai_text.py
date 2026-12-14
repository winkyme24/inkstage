from collections.abc import AsyncGenerator
from typing import Any

import httpx
from openai import AsyncOpenAI

from app.ai.errors import (
    ContentRefused,
    MalformedResponse,
    NotSupported,
    OutcomeUnknown,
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
from app.ai.providers.schema import plain_schema
from app.ai.types import ProviderCredential, TextDelta, TextRequest, TextResult
from app.core.config import Settings


def payload(request: TextRequest, credential: ProviderCredential) -> dict[str, Any]:
    if request.stop:
        raise NotSupported()
    params: dict[str, Any] = {
        "model": credential.model,
        "max_output_tokens": request.max_tokens,
        "input": [
            {"role": item.role, "content": item.content} for item in request.messages
        ],
        "store": False,
    }
    if system := request.system_block():
        params["instructions"] = system.content
    if request.temperature is not None:
        params["temperature"] = request.temperature
    if request.json_schema is not None:
        params["text"] = {
            "format": {
                "type": "json_schema",
                "name": "inkstage_output",
                "schema": plain_schema(request.json_schema),
                "strict": True,
            }
        }
    return params


def from_response(
    response: dict[str, Any],
    credential: ProviderCredential,
) -> TextResult:
    credential.usage = openai_usage(response.get("usage"), chat=False)
    error = mapping(response.get("error"))
    status = response.get("status")
    if (
        status == "failed"
        and not credential.response_completed
        and not response.get("output")
    ):
        raise event_error(error.get("code"), credential)
    credential.response_completed = True
    if error or status == "failed":
        raise event_error(error.get("code"), credential)
    reason = mapping(response.get("incomplete_details")).get("reason")
    parts = [
        part
        for item in response.get("output", [])
        if item.get("type") == "message"
        for part in item.get("content", [])
    ]
    if reason == "content_filter" or any(
        part.get("type") == "refusal" for part in parts
    ):
        raise ContentRefused()
    if status != "completed" and not (
        status == "incomplete" and reason == "max_output_tokens"
    ):
        raise MalformedResponse()
    return TextResult(
        text="".join(
            part["text"] for part in parts if part.get("type") == "output_text"
        ),
        stop_reason="max_tokens" if reason == "max_output_tokens" else "end",
        usage=credential.usage,
        provider_request_id=credential.request_id,
    )


class OpenAIAdapter:
    supports_json_schema = True

    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.settings = settings
        self.transport = transport

    def client(
        self, credential: ProviderCredential, http: httpx.AsyncClient
    ) -> AsyncOpenAI:
        return AsyncOpenAI(
            api_key=credential.key,
            base_url="https://api.openai.com/v1",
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
            async with await http_client(
                self.settings, transport=self.transport
            ) as http:
                params = payload(request, credential)
                client = self.client(credential, http)
                credential.request_started = True
                async with client.responses.with_streaming_response.create(
                    **params
                ) as raw:
                    credential.response_started = True
                    credential.request_id = request_id(raw.headers)
                    return from_response(response_object(await raw.json()), credential)

    async def stream_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> AsyncGenerator[TextDelta | TextResult, None]:
        credential.request_started = False
        with map_sdk_failures(
            credential, through_proxy=self.settings.outbound_proxy is not None
        ):
            async with await http_client(
                self.settings, transport=self.transport
            ) as http:
                params = payload(request, credential)
                client = self.client(credential, http)
                credential.request_started = True
                async with client.responses.with_streaming_response.create(
                    stream=True, **params
                ) as raw:
                    credential.response_started = True
                    credential.request_id = request_id(raw.headers)
                    async for event in sse_json(raw.iter_lines()):
                        kind = event.get("type")
                        if isinstance(kind, str) and kind.startswith(
                            "response.output_item."
                        ):
                            credential.response_has_content = True
                        if kind == "response.output_text.delta" and event.get("delta"):
                            yield TextDelta(text=event["delta"])
                        elif kind in (
                            "response.completed",
                            "response.incomplete",
                            "response.failed",
                        ):
                            credential.response_completed = kind != "response.failed"
                            yield from_response(
                                response_object(event.get("response")), credential
                            )
                            return
                        elif kind == "error":
                            raise event_error(event.get("code"), credential)
                raise OutcomeUnknown()
