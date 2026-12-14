from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.payer import Payer
from app.ai.router import AiRouter
from app.core.audit import ExtensionAudit
from app.core.config import Settings
from app.core.identity import Identity
from app.db.session import WriteSessions
from app.extensions.features import FeatureState
from app.services.runner import Runner

EXTENSION_API = 4


@dataclass(frozen=True)
class Core:
    session_factory: async_sessionmaker[AsyncSession]
    write_session_factory: WriteSessions
    ai: AiRouter
    runner: Runner
    settings: Settings
    audit: ExtensionAudit = ExtensionAudit()


class Extension(Protocol):
    name: str
    version: str
    api: int
    stores_project_data: bool

    def routers(self) -> list[APIRouter]: ...
    def features(self) -> frozenset[str]: ...
    async def feature_states(self, user: UUID) -> Mapping[str, FeatureState]: ...
    def messages(self) -> Mapping[str, Mapping[str, str]]: ...
    def audit_actions(self) -> frozenset[str]: ...
    def migrations(self) -> Path | None: ...
    def identity(self) -> Identity | None: ...
    def payers(self) -> Sequence[Payer]: ...
    async def startup(self, core: Core) -> None: ...
    async def interrupt_project(
        self, session: AsyncSession, owner: UUID, project_id: UUID
    ) -> Sequence[UUID]: ...
