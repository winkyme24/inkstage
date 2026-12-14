import os
import re
from pathlib import Path, PureWindowsPath

from starlette._utils import get_route_path
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import Match, Mount
from starlette.staticfiles import NotModifiedResponse, StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import http_error_handler

_CONTENT_SECURITY_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
# Lowercase words also fit Vite's hash alphabet. Revalidate ambiguous names.
_HASHED_ASSET = re.compile(r".+-(?![a-z]{8}\.)[A-Za-z0-9_-]{8}\.[A-Za-z0-9.]+")
_INVALID_FILENAME_CHARS = re.compile(r'[\x00-\x1f<>"|?*]')
_MAX_PATH_LENGTH = 2048
_MAX_PATH_SEGMENTS = 32
_MAX_SEGMENT_BYTES = 255
_MEDIA_TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/vnd.microsoft.icon",
    ".woff2": "font/woff2",
    ".map": "application/json",
    ".txt": "text/plain",
    ".webmanifest": "application/manifest+json",
}


def _usable_path(path: str) -> bool:
    if (
        len(path) > _MAX_PATH_LENGTH
        or path.count("/") > _MAX_PATH_SEGMENTS
        or _INVALID_FILENAME_CHARS.search(path)
    ):
        return False
    return all(
        len(part.encode("utf-8")) <= _MAX_SEGMENT_BYTES
        and not part.endswith((".", " "))
        and not PureWindowsPath(part).is_reserved()
        for part in path.split("/")
        if part
    )


def is_api_path(scope: Scope) -> bool:
    path = get_route_path(scope)
    return path == "/api" or path.startswith("/api/")


class ApiNosniff:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def secure_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Content-Type-Options"] = "nosniff"
            await send(message)

        if scope["type"] == "http" and is_api_path(scope):
            await self.app(scope, receive, secure_send)
        else:
            await self.app(scope, receive, send)


class WebMount(Mount):
    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        # Leave API misses, method errors and slash redirects to the main router.
        if scope["type"] in {"http", "websocket"} and is_api_path(scope):
            return Match.NONE, {}
        return super().matches(scope)


class WebStaticFiles(StaticFiles):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def secure_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = _CONTENT_SECURITY_POLICY
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                headers.setdefault("Cache-Control", "no-store")
            await send(message)

        try:
            if scope["type"] == "http" and scope["method"] in {"GET", "HEAD"}:
                url_path = get_route_path(scope)
                if any(
                    char in url_path for char in ("\\", ":", "\x00")
                ) or ".." in url_path.split("/"):
                    raise HTTPException(status_code=404)
                # Skip normalization and disk lookup of unusable request paths.
                if not _usable_path(url_path):
                    response = await self._missing_response(scope)
                    await response(scope, receive, secure_send)
                    return
            await super().__call__(scope, receive, secure_send)
        except HTTPException as exc:
            response = await http_error_handler(Request(scope), exc)
            await response(scope, receive, secure_send)

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or path == "index.html":
                raise
        return await self._missing_response(scope)

    async def _missing_response(self, scope: Scope) -> Response:
        if get_route_path(scope).lstrip("/").partition("/")[0] == "assets":
            raise HTTPException(status_code=404)
        return await super().get_response("index.html", scope)

    def lookup_path(self, path: str) -> tuple[str, os.stat_result | None]:
        try:
            return super().lookup_path(path)
        except OSError:
            # Filesystem-specific lookup errors are equivalent to a missing file.
            return "", None

    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        assert self.directory is not None
        asset = Path(full_path).relative_to(self.directory)
        response = FileResponse(
            full_path,
            status_code=status_code,
            stat_result=stat_result,
            media_type=_MEDIA_TYPES.get(
                asset.suffix.lower(), "application/octet-stream"
            ),
        )
        if asset.parts[0] == "assets" and _HASHED_ASSET.fullmatch(asset.name):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif asset.suffix.lower() == ".html":
            response.headers["Cache-Control"] = "no-store"
        else:
            response.headers["Cache-Control"] = "no-cache"
        if self.is_not_modified(response.headers, Headers(scope=scope)):
            return NotModifiedResponse(response.headers)
        return response
