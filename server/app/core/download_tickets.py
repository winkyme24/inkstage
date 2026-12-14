from collections.abc import Iterable
from dataclasses import dataclass
from hashlib import sha256
from secrets import token_urlsafe
from time import monotonic
from urllib.parse import urlencode
from uuid import UUID

from fastapi import Request
from starlette._utils import get_route_path

from app.core.errors import AppError

TICKET_TTL_SECONDS = 60
MAX_PER_SESSION = 8
_MAX_TOTAL = 1024


@dataclass(frozen=True)
class _Download:
    session_id: UUID
    path: str
    query_digest: bytes
    expires_at: float


class DownloadTickets:
    def __init__(self) -> None:
        self._entries: dict[str, _Download] = {}

    def issue(
        self, session_id: UUID, path: str, query: Iterable[tuple[str, str]]
    ) -> str:
        now = monotonic()
        for ticket, entry in list(self._entries.items()):
            if entry.expires_at > now:
                break
            del self._entries[ticket]
        for_session = [
            ticket
            for ticket, entry in self._entries.items()
            if entry.session_id == session_id
        ]
        if len(for_session) >= MAX_PER_SESSION:
            del self._entries[for_session[0]]
        if len(self._entries) >= _MAX_TOTAL:
            del self._entries[next(iter(self._entries))]
        token = token_urlsafe(32)
        self._entries[token] = _Download(
            session_id, path, _query_digest(query), now + TICKET_TTL_SECONDS
        )
        return token

    def matches(self, request: Request, session_id: UUID | None) -> bool:
        token: str = getattr(request.state, "download_ticket", "")
        entry = self._entries.get(token)
        return (
            request.method == "GET"
            and entry is not None
            and entry.expires_at > monotonic()
            and entry.session_id == session_id
            and entry.path == get_route_path(request.scope)
            and entry.query_digest == _query_digest(request.query_params.multi_items())
        )

    def consume(self, request: Request) -> None:
        token: str | None = getattr(request.state, "download_ticket", None)
        if token is None:
            return
        if not self.matches(request, getattr(request.state, "login_session_id", None)):
            raise AppError("auth.download_ticket_invalid", 403)
        # No await between lookup and removal. Only one GET can claim the ticket.
        del self._entries[token]


def _query_digest(query: Iterable[tuple[str, str]]) -> bytes:
    return sha256(urlencode(list(query)).encode("ascii")).digest()
