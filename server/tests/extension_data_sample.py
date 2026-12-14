import asyncio
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import String, event, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.auth import CurrentUser
from app.core.ownership import OwnedRepository, ProjectChildMixin
from app.db.base import Base
from app.db.models import User
from app.db.models.projects import project_child_constraints
from app.db.session import SessionDependency, WriteSession
from app.extensions import Core
from app.services.projects import project_children
from app.services.runner import Runner
from tests.extension_sample import SampleExtension

TABLE = "x_sample_runs"
COLLECTION = "/projects/{project_id}/runs"
ITEM = COLLECTION + "/{identifier}"


class RunColumns(ProjectChildMixin):
    status: Mapped[str] = mapped_column(String(20))


def map_sample_run() -> type[RunColumns]:
    class SampleRun(RunColumns, Base):
        __tablename__ = TABLE
        __table_args__ = project_child_constraints(TABLE)

    return SampleRun


class RunOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    status: str


class DataSample(SampleExtension):
    stores_project_data = True

    def __init__(self, run: type[RunColumns]) -> None:
        self.run = run
        self.started = asyncio.Event()
        self.stopped = asyncio.Event()

    def migrations(self) -> Path:
        return Path(__file__).with_name("extension_data_migrations")

    def routers(self) -> list[APIRouter]:
        router = APIRouter()

        @router.get(COLLECTION)
        async def list_runs(
            project_id: UUID, user: CurrentUser, session: SessionDependency
        ) -> list[RunOutput]:
            rows = await project_children(
                session, user.id, project_id, self.run, true()
            )
            return [RunOutput.model_validate(row) for row in await rows.list()]

        @router.get(ITEM)
        async def read_run(
            project_id: UUID,
            identifier: UUID,
            user: CurrentUser,
            session: SessionDependency,
        ) -> RunOutput:
            rows = await project_children(
                session, user.id, project_id, self.run, true()
            )
            return RunOutput.model_validate(await rows.get(identifier))

        @router.post(COLLECTION, status_code=202)
        async def start_run(
            project_id: UUID, request: Request, user: CurrentUser, session: WriteSession
        ) -> RunOutput:
            rows = await project_children(
                session, user.id, project_id, self.run, true(), for_update=True
            )
            run = await rows.create(status="running")
            runner: Runner = request.app.state.runner

            def spawn(_: Session) -> None:
                runner.spawn(run.id, self.wait_for_interruption())

            event.listen(session.sync_session, "after_commit", spawn, once=True)
            return RunOutput.model_validate(run)

        return [*super().routers(), router]

    async def wait_for_interruption(self) -> None:
        self.started.set()
        try:
            await asyncio.Future()
        finally:
            self.stopped.set()

    async def startup(self, core: Core) -> None:
        async with core.write_session_factory.begin() as session:
            for owner in (await session.scalars(select(User.id))).all():
                await self._interrupt(
                    OwnedRepository(
                        session, self.run, owner, self.run.status == "running"
                    )
                )

    async def interrupt_project(
        self, session: AsyncSession, owner: UUID, project_id: UUID
    ) -> Sequence[UUID]:
        # The project row is already locked and soft-deleted in this transaction.
        return await self._interrupt(
            OwnedRepository(
                session,
                self.run,
                owner,
                (self.run.project_id == project_id) & (self.run.status == "running"),
            )
        )

    async def _interrupt(self, rows: OwnedRepository[RunColumns]) -> list[UUID]:
        ids = [row.id for row in await rows.list(limit=None)]
        await rows.update_many(ids, status="interrupted")
        return ids
