from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.ownership import OwnedRepository, ProjectChildMixin
from app.db.models.projects import Project
from app.services.project_settings import ProjectSettings


def project_repository(
    session: AsyncSession, owner_id: UUID
) -> OwnedRepository[Project]:
    return OwnedRepository(session, Project, owner_id, Project.deleted_at.is_(None))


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

    async def update(self, identifier: UUID, **values: object) -> Child:
        if "project_id" in values:
            raise ValueError("A project child cannot be moved to another project")
        return await super().update(identifier, **values)


async def project_children[Child: ProjectChildMixin](
    session: AsyncSession,
    owner_id: UUID,
    project_id: UUID,
    model: type[Child],
    visible: ColumnElement[bool],
) -> ProjectChildRepository[Child]:
    project = await project_repository(session, owner_id).get(project_id)
    return ProjectChildRepository(session, model, project, visible)
