from collections.abc import Mapping, Sequence
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_error import AppError
from app.extensions import EXTENSION_API, Allowed, Core, FeatureState, feature_locked


class SampleExtension:
    name = "sample"
    version = "1.0"
    api = EXTENSION_API
    stores_project_data = False

    def routers(self) -> list[APIRouter]:
        router = APIRouter()

        # Use the local path of a password-change exemption to check that the
        # full registered path is used when the request guard runs.
        @router.post("/api/auth/me")
        async def sample_route(outcome: str = Query(default="ok")) -> dict[str, bool]:
            if outcome == "locked":
                feature_locked(f"{self.name}.sample", "unavailable")
            if outcome == "message":
                raise AppError(f"x.{self.name}.sample", 400)
            return {"ok": True}

        return [router]

    def messages(self) -> Mapping[str, Mapping[str, str]]:
        return {
            "en": {f"x.{self.name}.sample": "Sample message."},
            "zh-CN": {f"x.{self.name}.sample": "示例消息。"},
        }

    def features(self) -> frozenset[str]:
        return frozenset({"sample"})

    async def feature_states(self, user: UUID) -> Mapping[str, FeatureState]:
        return {"sample": Allowed()}

    def migrations(self) -> Path | None:
        return None

    async def startup(self, core: Core) -> None:
        pass

    async def interrupt_project(
        self, session: AsyncSession, owner: UUID, project_id: UUID
    ) -> Sequence[UUID]:
        return ()
