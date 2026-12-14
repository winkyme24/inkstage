from collections.abc import Mapping, Sequence
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.payer import Payer
from app.core.identity import Identity
from app.extensions import EXTENSION_API, Core, FeatureState
from tests.isolation.registry import IsolationContribution


class SampleExtension:
    name = "suite_sample"
    version = "1.0.0"
    api = EXTENSION_API
    stores_project_data = False

    def routers(self) -> list[APIRouter]:
        router = APIRouter()

        @router.get("/ping")
        async def ping() -> dict[str, bool]:
            return {"ok": True}

        return [router]

    def features(self) -> frozenset[str]:
        return frozenset()

    async def feature_states(self, user: UUID) -> Mapping[str, FeatureState]:
        return {}

    def messages(self) -> Mapping[str, Mapping[str, str]]:
        return {"en": {}, "zh-CN": {}}

    def migrations(self) -> Path | None:
        return None

    def identity(self) -> Identity | None:
        return None

    def payers(self) -> Sequence[Payer]:
        return ()

    async def startup(self, core: Core) -> None:
        pass

    async def interrupt_project(
        self, session: AsyncSession, owner: UUID, project_id: UUID
    ) -> Sequence[UUID]:
        return ()


def isolation() -> IsolationContribution:
    return IsolationContribution(
        resources={},
        route_allow_list={
            ("GET", "/api/x/suite_sample/ping"): "Constant response without owned data."
        },
    )
