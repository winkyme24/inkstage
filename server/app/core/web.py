import os
import re
from pathlib import Path

from starlette._utils import get_route_path
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Match, Mount
from starlette.staticfiles import StaticFiles
from starlette.types import Message, Receive, Scope, Send

from app.core.errors import http_error_handler

_CONTENT_SECURITY_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
_HASHED_ASSET = re.compile(r".+-[A-Za-z0-9_-]{8}\.[A-Za-z0-9.]+")


class WebMount(Mount):
    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        # Leave API misses, method errors and slash redirects to the main router.
        if scope["type"] in {"http", "websocket"}:
            path = get_route_path(scope)
            if path == "/api" or path.startswith("/api/"):
                return Match.NONE, {}
        return super().matches(scope)


class WebStaticFiles(StaticFiles):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def secure_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = _CONTENT_SECURITY_POLICY
                headers["X-Content-Type-Options"] = "nosniff"
                headers.setdefault("Cache-Control", "no-store")
            await send(message)

        try:
            await super().__call__(scope, receive, secure_send)
        except HTTPException as exc:
            response = await http_error_handler(Request(scope), exc)
            await response(scope, receive, secure_send)

    async def get_response(self, path: str, scope: Scope) -> Response:
        # Inspect the decoded URL before relying on the filesystem's containment check.
        url_path = get_route_path(scope)
        if any(
            char in url_path for char in ("\\", ":", "\x00")
        ) or ".." in url_path.split("/"):
            raise HTTPException(status_code=404)
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or path == "index.html":
                raise
        return await super().get_response("index.html", scope)

    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        assert self.directory is not None
        asset = Path(full_path).relative_to(self.directory)
        if asset.parts[0] == "assets" and _HASHED_ASSET.fullmatch(asset.name):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif asset.suffix.lower() == ".html":
            response.headers["Cache-Control"] = "no-store"
        else:
            response.headers["Cache-Control"] = "no-cache"
        return response
