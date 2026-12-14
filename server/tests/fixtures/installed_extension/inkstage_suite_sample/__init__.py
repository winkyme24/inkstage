from collections.abc import Mapping, Sequence
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import JSON, ForeignKeyConstraint, text, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.ai.payer import Payer
from app.core.auth import CurrentUser
from app.core.identity import Identity
from app.core.ownership import ProjectChildMixin
from app.db.base import Base
from app.db.models.projects import project_child_constraints
from app.db.session import SessionDependency, WriteSession
from app.extensions import EXTENSION_API, Core, FeatureState
from app.services.projects import project_children
from tests.isolation.registry import IsolationContribution, Resource, UndoJsonColumn

COLLECTION = "/projects/{project_id}/records"
ITEM = COLLECTION + "/{identifier}"
PREFIX = "/api/x/suite_sample"


class SampleRecord(ProjectChildMixin, Base):
    __tablename__ = "x_suite_sample_records"
    __table_args__ = (
        *project_child_constraints(__tablename__),
        ForeignKeyConstraint(
            ("scene_version_id", "owner_id"),
            ("scene_versions.id", "scene_versions.owner_id"),
        ),
    )

    scene_version_id: Mapped[UUID | None]
    snapshot: Mapped[dict[str, bool]] = mapped_column(JSON, server_default=text("'{}'"))


class SampleExtension:
    name = "suite_sample"
    version = "1.0.0"
    api = EXTENSION_API
    stores_project_data = True

    def routers(self) -> list[APIRouter]:
        router = APIRouter()

        @router.get("/ping")
        async def ping() -> dict[str, bool]:
            return {"ok": True}

        @router.get(COLLECTION)
        async def list_records(
            project_id: UUID, user: CurrentUser, session: SessionDependency
        ) -> list[dict[str, UUID]]:
            rows = await project_children(
                session, user.id, project_id, SampleRecord, true()
            )
            return [{"id": row.id} for row in await rows.list()]

        @router.get(ITEM)
        async def read_record(
            project_id: UUID,
            identifier: UUID,
            user: CurrentUser,
            session: SessionDependency,
        ) -> dict[str, UUID]:
            rows = await project_children(
                session, user.id, project_id, SampleRecord, true()
            )
            return {"id": (await rows.get(identifier)).id}

        @router.post(COLLECTION, status_code=201)
        async def create_record(
            project_id: UUID, user: CurrentUser, session: WriteSession
        ) -> dict[str, UUID]:
            rows = await project_children(
                session, user.id, project_id, SampleRecord, true(), for_update=True
            )
            return {"id": (await rows.create(snapshot={"created": True})).id}

        return [router]

    def features(self) -> frozenset[str]:
        return frozenset()

    async def feature_states(self, user: UUID) -> Mapping[str, FeatureState]:
        return {}

    def messages(self) -> Mapping[str, Mapping[str, str]]:
        return {"en": {}, "zh-CN": {}}

    def migrations(self) -> Path:
        return Path(__file__).with_name("migrations")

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
    from tests.isolation.test_isolation import create_project

    return IsolationContribution(
        resources={
            SampleRecord: Resource(
                PREFIX + COLLECTION,
                PREFIX + ITEM,
                {},
                {},
                item_methods=("GET",),
                parent=create_project,
            ),
        },
        route_allow_list={
            ("GET", "/api/x/suite_sample/ping"): "Constant response without owned data."
        },
        undo_json_columns={
            (SampleRecord.__tablename__, "snapshot"): UndoJsonColumn(
                "snapshot",
                "Stores only boolean flags copied when the record was created.",
            )
        },
    )
