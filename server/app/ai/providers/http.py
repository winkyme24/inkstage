import json
import logging
import re
import ssl
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any

import anthropic
import httpx
import httpx2
import openai

from app.ai.errors import (
    RETRYABLE_ERRORS,
    AccessDenied,
    AuthFailed,
    ContentRefused,
    InvalidRequest,
    MalformedResponse,
    OutcomeUnknown,
    ProviderError,
    ProviderUnavailable,
    ProxyConnectionFailed,
    ProxyTunnelRefused,
    RateLimited,
    Timeout,
)
from app.ai.types import ProviderCredential, Usage
from app.core.config import Settings
from app.core.errors import AppError
from app.core.net import validate_outbound_url, validate_outbound_url_offline

# SDK and network debug logging can contain prompts or proxy authorization.
for name in ("anthropic", "openai", "httpcore", "httpcore2"):
    logging.getLogger(name).setLevel(logging.CRITICAL + 1)


class PinnedTransport(httpx.AsyncBaseTransport):
    def __init__(
        self,
        origin: httpx.URL,
        addresses: tuple[str, ...],
        transport: httpx.AsyncBaseTransport,
    ) -> None:
        self.origin = origin
        self.addresses = addresses
        self.transport = transport

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if (url.scheme, url.host, url.port) != (
            self.origin.scheme,
            self.origin.host,
            self.origin.port,
        ):
            raise httpx.ConnectError("Unexpected provider origin")
        headers = request.headers.copy()
        headers["Host"] = url.netloc.decode("ascii")
        pinned = httpx.Request(
            request.method,
            url.copy_with(host=self.addresses[0]),
            headers=headers,
            stream=request.stream,
            extensions={
                **request.extensions,
                "sni_hostname": url.raw_host.decode("ascii"),
            },
        )
        return await self.transport.handle_async_request(pinned)

    async def aclose(self) -> None:
        await self.transport.aclose()


async def http_client(
    settings: Settings,
    base_url: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    if base_url is not None:
        try:
            if settings.outbound_proxy is not None:
                validate_outbound_url_offline(base_url)
            else:
                addresses = await validate_outbound_url(
                    base_url,
                    allow_private=settings.allow_private_base_urls,
                    dns_timeout=settings.dns_timeout_seconds,
                )
                transport = PinnedTransport(
                    httpx.URL(base_url),
                    addresses,
                    transport or httpx.AsyncHTTPTransport(trust_env=False),
                )
        except (AppError, httpx.InvalidURL):
            raise InvalidRequest() from None
    return httpx.AsyncClient(
        transport=transport,
        proxy=str(settings.outbound_proxy)
        if settings.outbound_proxy is not None and transport is None
        else None,
        timeout=settings.ai_timeout_seconds,
        follow_redirects=False,
        trust_env=False,
    )


def request_id(headers: httpx.Headers | httpx2.Headers) -> str | None:
    value = headers.get("request-id") or headers.get("x-request-id")
    return value if value and re.fullmatch(r"[A-Za-z0-9_.:-]{1,255}", value) else None


def event_error(code: object, credential: ProviderCredential) -> ProviderError:
    if not credential.response_completed and not credential.response_has_content:
        credential.refused_before_work = True
    if code in ("rate_limit_error", "rate_limit_exceeded"):
        return RateLimited()
    if code in ("authentication_error", "invalid_api_key"):
        return AuthFailed()
    if code == "permission_error":
        return AccessDenied()
    if code in ("invalid_request_error", "context_length_exceeded"):
        return InvalidRequest()
    if code in ("content_filter", "content_policy_violation"):
        return ContentRefused()
    return ProviderUnavailable()


def transport_failure(
    exc: BaseException, credential: ProviderCredential
) -> ProviderError:
    # The SDK wraps HTTP transport failures. A timeout alone says nothing
    # about whether the provider might already have processed the request.
    cause = (
        exc.__cause__
        if isinstance(exc, (openai.APIConnectionError, anthropic.APIConnectionError))
        else exc
    )
    if not credential.response_started:
        if credential.proxy_reached is not None:
            if isinstance(cause, (httpx.ProxyError, httpx2.ProxyError)):
                credential.proxy_reached = True
                return ProxyTunnelRefused()
            tls_cause = cause
            while tls_cause is not None:
                if isinstance(tls_cause, ssl.SSLError):
                    credential.proxy_reached = True
                    return ProviderUnavailable()
                # httpcore re-raises from None after closing the failed connection.
                tls_cause = tls_cause.__cause__ or tls_cause.__context__
            if isinstance(
                cause,
                (
                    httpx.ConnectError,
                    httpx.ConnectTimeout,
                    httpx2.ConnectError,
                    httpx2.ConnectTimeout,
                ),
            ):
                return ProxyConnectionFailed()
        if isinstance(cause, (httpx.ConnectError, httpx2.ConnectError)):
            return ProviderUnavailable()
        if isinstance(
            cause,
            (
                httpx.ConnectTimeout,
                httpx2.ConnectTimeout,
                httpx.PoolTimeout,
                httpx2.PoolTimeout,
            ),
        ):
            return Timeout()
    return OutcomeUnknown()


@contextmanager
def sdk_failures(credential: ProviderCredential) -> Iterator[None]:
    try:
        yield
    except (openai.APIStatusError, anthropic.APIStatusError) as exc:
        if credential.proxy_reached is not None:
            credential.proxy_reached = True
        credential.request_id = request_id(exc.response.headers)
        status = exc.status_code
        credential.refused_before_work = 400 <= status < 600
        if status == 429:
            raise RateLimited() from None
        if status == 401:
            raise AuthFailed() from None
        if status == 403:
            raise AccessDenied() from None
        if 400 <= status < 500:
            body = mapping(exc.body)
            code = mapping(body.get("error", body)).get("code")
            if code in ("content_filter", "content_policy_violation"):
                raise ContentRefused() from None
            raise InvalidRequest() from None
        if 500 <= status < 600:
            raise ProviderUnavailable() from None
        raise MalformedResponse() from None
    except (
        openai.APIConnectionError,
        anthropic.APIConnectionError,
        httpx.HTTPError,
        httpx2.HTTPError,
    ) as exc:
        failure = transport_failure(exc, credential)
        credential.refused_before_work = not isinstance(failure, OutcomeUnknown)
        raise failure from None
    except (openai.APIError, anthropic.APIError):
        # An unclassified SDK failure cannot establish that no request was sent.
        raise OutcomeUnknown() from None


@contextmanager
def map_sdk_failures(
    credential: ProviderCredential, *, through_proxy: bool = False
) -> Iterator[None]:
    if through_proxy:
        credential.proxy_reached = False
    try:
        with sdk_failures(credential):
            yield
    except OutcomeUnknown:
        if not credential.preserve_reported_usage:
            credential.usage = None
        raise
    except RETRYABLE_ERRORS:
        if credential.response_completed:
            raise MalformedResponse() from None
        raise
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        # Parser failures must not send a potentially billable call again.
        raise MalformedResponse() from None
    finally:
        if through_proxy and credential.response_started:
            credential.proxy_reached = True


def mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def response_object(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise MalformedResponse()
    return value


def count(value: object) -> int | None:
    return value if type(value) is int and 0 <= value <= 2**63 - 1 else None


def detail_count(details: object, field: str) -> int | None:
    if details is None:
        return 0
    if not isinstance(details, dict):
        return None
    return count(details.get(field, 0))


def openai_usage(value: object, *, chat: bool) -> Usage | None:
    raw = mapping(value)
    if not raw:
        return None
    input_key, output_key = (
        ("prompt_tokens", "completion_tokens")
        if chat
        else ("input_tokens", "output_tokens")
    )
    inputs = raw.get(input_key + "_details")
    outputs = raw.get(output_key + "_details")
    total = count(raw.get(input_key))
    read = detail_count(inputs, "cached_tokens")
    write = detail_count(inputs, "cache_write_tokens")
    uncached = (
        count(total - read - write)
        if total is not None and read is not None and write is not None
        else None
    )
    return Usage(
        token_in=uncached,
        token_cache_write=write,
        token_cache_read=read,
        token_out=count(raw.get(output_key)),
        token_reasoning=detail_count(outputs, "reasoning_tokens"),
    )


async def sse_json(
    lines: AsyncIterator[str], *, require_done: bool = False
) -> AsyncIterator[dict[str, Any]]:
    data: list[str] = []
    async for line in lines:
        if line == "" and data:
            payload = "\n".join(data)
            data.clear()
            if payload.strip() == "[DONE]":
                return
            yield response_object(json.loads(payload))
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data:
        payload = "\n".join(data)
        if payload.strip() == "[DONE]":
            return
        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            # EOF left an unterminated event, with no explicit provider outcome.
            raise OutcomeUnknown() from None
        yield response_object(event)
    if require_done:
        raise OutcomeUnknown()
