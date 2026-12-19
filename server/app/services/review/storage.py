from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only
from sqlalchemy.sql.elements import ColumnElement

from app.core.ownership import ProjectChildMixin
from app.db.models import (
    Entity,
    OutlineNode,
    Project,
    ProjectRule,
    ReviewFinding,
    ReviewRun,
    Scene,
    SceneVersion,
)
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


async def visible_references(
    session: AsyncSession,
    project: Project,
    refs: Sequence[dict[str, object]],
) -> set[tuple[str, str]]:
    models: dict[str, tuple[type[ProjectChildMixin], ColumnElement[bool]]] = {
        "rule": (ProjectRule, ProjectRule.deleted_at.is_(None)),
        "card": (Entity, Entity.deleted_at.is_(None)),
        "node": (OutlineNode, OutlineNode.deleted_at.is_(None)),
        "scene": (Scene, Scene.deleted_at.is_(None)),
    }
    visible: set[tuple[str, str]] = set()
    for kind, (model, live) in models.items():
        ids = reference_ids(refs, kind)
        if ids:
            targets = await ProjectChildRepository(session, model, project, live).list(
                limit=None,
                extra=(model.id.in_(ids),),
                options=(load_only(model.id),),
            )
            visible.update((kind, str(target.id)) for target in targets)
    version_ids = reference_ids(refs, "version")
    if version_ids:
        versions = await ProjectChildRepository(
            session, SceneVersion, project, SceneVersion.erased_at.is_(None)
        ).list(
            limit=None,
            extra=(SceneVersion.id.in_(version_ids),),
            options=(load_only(SceneVersion.id, SceneVersion.scene_id),),
        )
        live_scenes = {
            scene.id
            for scene in await ProjectChildRepository(
                session, Scene, project, Scene.deleted_at.is_(None)
            ).list(
                limit=None,
                extra=(Scene.id.in_({version.scene_id for version in versions}),),
                options=(load_only(Scene.id),),
            )
        }
        visible.update(
            ("version", str(version.id))
            for version in versions
            if version.scene_id in live_scenes
        )
    return visible


def reference_ids(refs: Sequence[dict[str, object]], kind: str) -> set[UUID]:
    return {
        UUID(identifier)
        for ref in refs
        if ref.get("kind") == kind and isinstance(identifier := ref.get("id"), str)
    }
