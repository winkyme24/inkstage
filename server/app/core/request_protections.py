import logging
import re
from ipaddress import IPv6Address, ip_address
from urllib.parse import unquote_to_bytes, urlsplit

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import RedirectResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.errors import AppError, error_response
from app.core.web import is_api_path

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
LOOPBACK_NAMES = frozenset({"127.0.0.1", "localhost", "[::1]"})
_AUTHORITY = re.compile(r"(\[[0-9a-fA-F:]+\]|[a-zA-Z0-9.-]+)(?::([0-9]{1,5}))?")
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _host(value: str, scheme: str) -> tuple[str, int] | None:
    match = _AUTHORITY.fullmatch(value)
    if match is None:
        return None
    return match[1].lower(), int(match[2]) if match[2] else _DEFAULT_PORTS[scheme]


def _origin(value: str) -> tuple[str, str, int] | None:
    scheme, separator, authority = value.partition("://")
    scheme = scheme.lower()
    if not separator or scheme not in _DEFAULT_PORTS:
        return None
    host = _host(authority, scheme)
    return (scheme, *host) if host is not None else None


def _loopback_listener(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        address = ip_address(host)
    except ValueError:
        return False
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_loopback


class RequestProtections:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    def refusal(self, request: Request) -> str | None:
        settings = self.settings
        server_name, server_port = request.scope.get("server") or ("", None)
        if not settings.local_network and not _loopback_listener(server_name):
            return "auth.host_not_allowed"
        scheme = request.scope.get("scheme", "http")
        if scheme not in _DEFAULT_PORTS:
            return "auth.host_not_allowed"
        hosts = request.headers.getlist("host")
        host = hosts[0] if len(hosts) == 1 else ""
        public = settings.public_url
        public_match = public is not None and _host(host, public.scheme) == (
            public.host,
            public.port,
        )
        local_host = _host(host, scheme)
        local_match = (
            local_host is not None
            and local_host[0] in LOOPBACK_NAMES
            and local_host[1] == server_port
            and (public is not None or server_name in {"127.0.0.1", "::1", "localhost"})
        )
        if not (local_match or public_match):
            return "auth.host_not_allowed"
        if not is_api_path(request.scope):
            return None
        if any(
            value.strip().lower() == "cross-site"
            for header in request.headers.getlist("sec-fetch-site")
            for value in header.split(",")
        ):
            return "auth.cross_site_not_allowed"
        if request.method not in SAFE_METHODS:
            origins = request.headers.getlist("origin")
            origin = _origin(origins[0]) if len(origins) == 1 else None
            allowed = {_origin(value) for value in settings.allowed_origins}
            if origin is None or origin not in allowed:
                return "auth.origin_not_allowed"
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        if code := self.refusal(request):
            response = error_response(request, AppError(code, 403))
            response.headers["X-Content-Type-Options"] = "nosniff"
            await response(scope, receive, send)
            return
        public = self.settings.public_url
        host = _host(request.headers["host"], scope["scheme"])
        if (
            public is not None
            and public.host in LOOPBACK_NAMES
            and host is not None
            and host[0] in LOOPBACK_NAMES
            and host[1] == public.port
            and host[0] != public.host
            and request.method in {"GET", "HEAD"}
            and not is_api_path(scope)
        ):
            url = request.url.replace(
                scheme=public.scheme, netloc=urlsplit(str(public)).netloc
            )
            await RedirectResponse(str(url), headers={"Cache-Control": "no-store"})(
                scope, receive, send
            )
            return

        ticket = request.query_params.getlist("ticket")
        if not ticket or not is_api_path(scope):
            await self.app(scope, receive, send)
            return
        # Keep the credential out of redirects and framework validation errors.
        scope = {
            **scope,
            "query_string": b"&".join(
                pair
                for pair in scope["query_string"].split(b"&")
                if unquote_to_bytes(pair.partition(b"=")[0]) != b"ticket"
            ),
        }
        scope.setdefault("state", {})["download_ticket"] = (
            ticket[0] if len(ticket) == 1 else ""
        )

        async def private_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["Referrer-Policy"] = "no-referrer"
            await send(message)

        await self.app(scope, receive, private_send)


class _AccessLogWithoutQuery(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        # Both Uvicorn HTTP implementations pass this five-argument record.
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            record.args = (*args[:2], args[2].partition("?")[0], *args[3:])
        return True


def protect_access_log() -> None:
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, _AccessLogWithoutQuery) for item in logger.filters):
        logger.addFilter(_AccessLogWithoutQuery())
