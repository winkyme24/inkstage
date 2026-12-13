from uuid import UUID

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.db.base import utc_now
from app.db.models import Entity, Project, Scene, SceneAdaptation, SceneVersion
from app.services.projects import ProjectChildRepository, project_repository


async def screenplay_speakers(
    session: AsyncSession, project: Project
) -> dict[str, str]:
    cards = await ProjectChildRepository(
        session,
        Entity,
        project,
        Entity.deleted_at.is_(None) & (Entity.kind == "character"),
    ).list(
        limit=None,
        options=(load_only(Entity.name, Entity.aliases, raiseload=True),),
    )
    names = {card.name: card.name for card in cards}
    for card in cards:
        for alias in card.aliases:
            if names.setdefault(alias, card.name) != card.name:
                names[alias] = alias
    return names


def prose_has_changed(
    current: UUID | None, source: UUID | None, checked: UUID | None
) -> bool:
    return (source is not None or checked is not None) and current not in {
        identifier for identifier in (source, checked) if identifier is not None
    }


class SceneAdaptations:
    def __init__(self, session: AsyncSession, project: Project) -> None:
        self.session = session
        self.project = project
        self.rows = ProjectChildRepository(
            session, SceneAdaptation, project, SceneAdaptation.form == "screenplay"
        )

    async def newest_generated(self, scene_id: UUID) -> SceneVersion | None:
        rows = await ProjectChildRepository(
            self.session,
            SceneVersion,
            self.project,
            (SceneVersion.scene_id == scene_id)
            & (SceneVersion.format == "screenplay")
            & SceneVersion.run_id.is_not(None)
            & SceneVersion.erased_at.is_(None),
        ).list(
            limit=1,
            order_by=(SceneVersion.version_number.desc(),),
            options=(
                load_only(SceneVersion.id, SceneVersion.version_number, raiseload=True),
            ),
        )
        return rows[0] if rows else None

    async def get(self, scene_id: UUID) -> SceneAdaptation | None:
        await self._scene(scene_id)
        rows = await self.rows.list(
            limit=1, extra=(SceneAdaptation.scene_id == scene_id,)
        )
        return rows[0] if rows else None

    async def _scene(self, scene_id: UUID) -> Scene:
        return await ProjectChildRepository(
            self.session, Scene, self.project, true()
        ).get(scene_id)

    async def _lock(self) -> None:
        await project_repository(self.session, self.project.owner_id).get(
            self.project.id, for_update=True
        )

    async def _save(
        self, scene_id: UUID, **values: UUID | bool | None
    ) -> SceneAdaptation:
        row = await self.get(scene_id)
        if row is None:
            return await self.rows.create(
                scene_id=scene_id, form="screenplay", **values
            )
        return await self.rows.update(row.id, **values)

    async def choose(self, scene_id: UUID, version_id: UUID | None) -> SceneAdaptation:
        from app.services.scene_versions import SceneVersions
        from app.services.scenes import SceneStore

        await self._lock()
        scene = await self._scene(scene_id)
        checked = None
        if version_id is not None:
            versions = ProjectChildRepository(
                self.session,
                SceneVersion,
                self.project,
                (SceneVersion.scene_id == scene_id)
                & (SceneVersion.format == "screenplay")
                & SceneVersion.erased_at.is_(None),
            )
            version = await versions.get(version_id)
            if version.source_version_id is None:
                checked = scene.chosen_version_id
            await SceneVersions(
                SceneStore(self.session, self.project), "screenplay"
            )._record_choice(version)
        result = await self._save(
            scene_id,
            chosen_version_id=version_id,
            checked_version_id=checked,
            checked_explicitly=False,
        )
        await ProjectChildRepository(self.session, Scene, self.project, true()).update(
            scene.id, updated_at=utc_now()
        )
        return result

    async def check(
        self, scene_id: UUID, version_id: UUID | None, *, allow_erased: bool = False
    ) -> SceneAdaptation:
        await self._lock()
        if version_id is not None:
            await ProjectChildRepository(
                self.session,
                SceneVersion,
                self.project,
                (SceneVersion.scene_id == scene_id)
                & (SceneVersion.format == "prose")
                & (true() if allow_erased else SceneVersion.erased_at.is_(None)),
            ).get(version_id)
        return await self._save(
            scene_id,
            checked_version_id=version_id,
            checked_explicitly=version_id is not None,
        )
