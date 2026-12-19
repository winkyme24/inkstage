from uuid import UUID

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Project, ReviewFinding, ReviewRun
from app.services.projects import ProjectChildRepository


def without_quote(ref: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in ref.items() if key != "quote"}


async def clear_findings(
    repo: ProjectChildRepository[ReviewFinding],
) -> None:
    for row in await repo.list(limit=None):
        await repo.update(
            row.id,
            quote=None,
            note=None,
            basis=None,
            refs=[without_quote(ref) for ref in row.refs],
        )


async def erase_version_findings(
    session: AsyncSession,
    project: Project,
    version_id: UUID,
) -> None:
    reviews = await ProjectChildRepository(session, ReviewRun, project, true()).list(
        limit=None,
        extra=(ReviewRun.version_id == version_id,),
    )
    if reviews:
        await clear_findings(
            ProjectChildRepository(
                session,
                ReviewFinding,
                project,
                ReviewFinding.run_id.in_([run.id for run in reviews]),
            )
        )
