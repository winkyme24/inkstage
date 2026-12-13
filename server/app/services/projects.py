from collections.abc import AsyncIterator, Iterable, Sequence
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.interfaces import ORMOption
from sqlalchemy.sql.elements import ColumnElement

from app.core.ownership import OwnedRepository, ProjectChildMixin
from app.db.models.projects import Project
from app.db.session import WriteSessions
from app.services.project_settings import ProjectSettings


def project_repository(
    session: AsyncSession,
    owner_id: UUID,
    *,
    deleted: bool = False,
    include_deleted: bool = False,
) -> OwnedRepository[Project]:
    visible: ColumnElement[bool]
    if include_deleted:
        visible = true()
    else:
        visible = (
            Project.deleted_at.is_not(None) if deleted else Project.deleted_at.is_(None)
        )
    return OwnedRepository(session, Project, owner_id, visible)


async def load_project_settings(
    session: AsyncSession, owner_id: UUID, project_id: UUID
) -> ProjectSettings:
    project = await project_repository(session, owner_id).get(project_id)
    return ProjectSettings.from_storage(project.settings)


class ProjectChildRepository[Child: ProjectChildMixin](OwnedRepository[Child]):
    def __init__(
        self,
        session: AsyncSession,
        model: type[Child],
        project: Project,
        visible: ColumnElement[bool],
    ) -> None:
        super().__init__(
            session, model, project.owner_id, (model.project_id == project.id) & visible
        )
        self.project_id = project.id

    async def create(self, **values: object) -> Child:
        values["project_id"] = self.project_id
        return await super().create(**values)

    async def create_many(
        self,
        rows: Sequence[dict[str, object]],
        *,
        options: tuple[ORMOption, ...] = (),
    ) -> list[Child]:
        return await super().create_many(
            [{**row, "project_id": self.project_id} for row in rows], options=options
        )

    async def update(self, identifier: UUID, **values: object) -> Child:
        if "project_id" in values:
            raise ValueError("A project child cannot be moved to another project")
        return await super().update(identifier, **values)

    async def update_many(self, identifiers: Iterable[UUID], **values: object) -> None:
        if "project_id" in values:
            raise ValueError("A project child cannot be moved to another project")
        await super().update_many(identifiers, **values)


async def project_children[Child: ProjectChildMixin](
    session: AsyncSession,
    owner_id: UUID,
    project_id: UUID,
    model: type[Child],
    visible: ColumnElement[bool],
    *,
    for_update: bool = False,
) -> ProjectChildRepository[Child]:
    project = await project_repository(session, owner_id).get(
        project_id, for_update=for_update
    )
    return ProjectChildRepository(session, model, project, visible)


@asynccontextmanager
async def project_writer(
    factory: WriteSessions,
    owner_id: UUID,
    project_id: UUID,
    *,
    include_deleted: bool = False,
) -> AsyncIterator[tuple[AsyncSession, Project]]:
    # The write factory starts an immediate transaction on SQLite. PostgreSQL
    # locks the project row to serialize writes within the project.
    async with factory.begin() as session:
        project = await project_repository(
            session, owner_id, include_deleted=include_deleted
        ).get(project_id, for_update=True)
        yield session, project
