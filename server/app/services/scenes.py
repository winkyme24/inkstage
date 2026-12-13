from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import case, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core.errors import AppError
from app.core.ownership import read_from_visible
from app.core.user_text import STORED_TEXT
from app.db.base import utc_now
from app.db.models import Entity, OutlineNode, Project, Scene, SceneCast, SceneNode
from app.services.entity_data import invalid_field
from app.services.outline import OutlineStore, outline_tree
from app.services.outline_order import POSITION_GAP
from app.services.output_data import LayoutChange
from app.services.output_layouts import OutputLayouts
from app.services.projects import ProjectChildRepository, project_repository
from app.services.scene_data import (
    CastEntry,
    MissingSceneCards,
    SceneBrief,
    ScenePlan,
    ScenePlanPatch,
    Writing,
)

MAX_POSITION = 2**63 - 1


def check_revision(actual: int, expected: int) -> None:
    if actual != expected:
        raise AppError("revision_conflict", 409, {"current_revision": actual})


def scene_repository(
    session: AsyncSession, project: Project, *, deleted: bool = False
) -> ProjectChildRepository[Scene]:
    visible = Scene.deleted_at.is_not(None) if deleted else Scene.deleted_at.is_(None)
    return ProjectChildRepository(session, Scene, project, visible)


async def live_node_links(
    session: AsyncSession, project: Project, node_ids: set[UUID]
) -> set[UUID]:
    if not node_ids:
        return set()
    links = ProjectChildRepository(session, SceneNode, project, true())
    result = await read_from_visible(
        session,
        lambda link, scene: (
            select(link.c.node_id).join(scene, scene.c.id == link.c.scene_id).distinct()
        ),
        links.visible_rows(SceneNode.node_id.in_(node_ids)),
        scene_repository(session, project).visible_rows(),
    )
    return set(result.scalars())


async def live_card_links(session: AsyncSession, project: Project) -> set[UUID]:
    scenes = await scene_repository(session, project).list(
        limit=None,
        options=(load_only(Scene.id, Scene.place_id, Scene.brief, raiseload=True),),
    )
    links = ProjectChildRepository(session, SceneCast, project, true())
    result = await read_from_visible(
        session,
        lambda cast, scene: (
            select(cast.c.character_id)
            .join(scene, scene.c.id == cast.c.scene_id)
            .distinct()
        ),
        links.visible_rows(),
        scene_repository(session, project).visible_rows(),
    )
    refs: set[UUID] = set(result.scalars())
    for scene in scenes:
        brief = SceneBrief.model_validate(scene.brief, context=STORED_TEXT)
        refs.update(brief.extra_card_ids)
        refs.update(ref for ref in (scene.place_id, brief.pov_id) if ref is not None)
    return refs


@dataclass(frozen=True)
class ImportedScene:
    plan: ScenePlan
    position: int | None
    created_at: datetime | None
    deleted_at: datetime | None


def scene_values(
    plan: ScenePlan,
    position: int | None,
    created_at: datetime | None,
    deleted_at: datetime | None,
) -> dict[str, object]:
    return {
        "title": plan.title,
        "narrative_pos": position,
        "place_id": plan.place_id,
        "brief": plan.brief.model_dump(mode="json"),
        "deleted_at": deleted_at,
        **({"created_at": created_at} if created_at is not None else {}),
    }


def validate_plan_shape(plan: ScenePlan) -> None:
    if len(set(plan.outline_node_ids)) != len(plan.outline_node_ids):
        raise invalid_field("body.outline_node_ids", "duplicate_id")
    if len({row.character_id for row in plan.cast}) != len(plan.cast):
        raise invalid_field("body.cast", "duplicate_id")


class SceneStore:
    def __init__(self, session: AsyncSession, project: Project) -> None:
        self.session = session
        self.project = project
        self.live = scene_repository(session, project)
        self.trash = scene_repository(session, project, deleted=True)
        self.all = ProjectChildRepository(session, Scene, project, true())
        self._cards = ProjectChildRepository(
            session, Entity, project, Entity.deleted_at.is_(None)
        )
        self._cast = ProjectChildRepository(session, SceneCast, project, true())
        self._links = ProjectChildRepository(session, SceneNode, project, true())
        self._nodes = OutlineStore(session, project)
        self._layouts = OutputLayouts(session, project)
        self.layout_changes: list[LayoutChange] = []

    async def lock(self, *, include_deleted: bool = False) -> Project:
        return await project_repository(
            self.session, self.project.owner_id, include_deleted=include_deleted
        ).get(self.project.id, for_update=True)

    async def list_scenes(self, *, deleted: bool = False) -> list[Scene]:
        return await (self.trash if deleted else self.live).list(
            limit=None,
            order_by=(Scene.narrative_pos.asc().nulls_last(), Scene.id.asc()),
        )

    async def outline_node_ids(
        self, scene_id: UUID, *, deleted: bool = False
    ) -> list[UUID]:
        await (self.trash if deleted else self.live).get(scene_id)
        return (await self.outline_links({scene_id})).get(scene_id, [])

    async def outline_links(self, scene_ids: set[UUID]) -> dict[UUID, list[UUID]]:
        if not scene_ids:
            return {}
        linked = defaultdict(list)
        for row in await self._links.list(
            limit=None, extra=(SceneNode.scene_id.in_(scene_ids),)
        ):
            linked[row.node_id].append(row.scene_id)
        result: dict[UUID, list[UUID]] = defaultdict(list)
        for node in await self._outline_order():
            for identifier in linked[node.id]:
                result[identifier].append(node.id)
        return result

    async def plan(self, scene_id: UUID, *, deleted: bool = False) -> ScenePlan:
        plan, _ = await self.plan_with_missing(scene_id, deleted=deleted)
        return plan

    async def plan_with_missing(
        self, scene_id: UUID, *, deleted: bool = False
    ) -> tuple[ScenePlan, MissingSceneCards]:
        scene = await (self.trash if deleted else self.live).get(scene_id)
        brief = SceneBrief.model_validate(scene.brief, context=STORED_TEXT)
        cast = await self._cast.list(
            limit=None, extra=(SceneCast.scene_id == scene_id,)
        )
        card_ids = {member.character_id for member in cast} | set(brief.extra_card_ids)
        card_ids.update(
            ref for ref in (scene.place_id, brief.pov_id) if ref is not None
        )
        kinds: dict[UUID | None, str] = {
            card.id: card.kind
            for card in await self._cards.list(
                limit=None, extra=(Entity.id.in_(card_ids),)
            )
        }
        plan = ScenePlan.model_validate(
            {
                "title": scene.title,
                "place_id": scene.place_id
                if kinds.get(scene.place_id) == "place"
                else None,
                "brief": brief.model_copy(
                    update={
                        "pov_id": brief.pov_id
                        if kinds.get(brief.pov_id) == "character"
                        else None,
                        "extra_card_ids": [
                            value for value in brief.extra_card_ids if value in kinds
                        ],
                    }
                ),
                "cast": [
                    {"character_id": member.character_id, "note": member.note}
                    for member in cast
                    if kinds.get(member.character_id) == "character"
                ],
                "outline_node_ids": (await self.outline_links({scene_id})).get(
                    scene_id, []
                ),
            },
            context=STORED_TEXT,
        )
        return plan, MissingSceneCards(
            place_id=scene.place_id if plan.place_id is None else None,
            pov_id=brief.pov_id if plan.brief.pov_id is None else None,
            cast=[
                member.character_id
                for member in cast
                if kinds.get(member.character_id) != "character"
            ],
            extra_card_ids=[
                identifier
                for identifier in brief.extra_card_ids
                if identifier not in kinds
            ],
        )

    async def _outline_order(self) -> list[OutlineNode]:
        roots, unplaced = outline_tree(await self._nodes.list_nodes())
        return [node for branch in [*roots, *unplaced] for node in branch.walk()]

    async def scene_ids(self, node_id: UUID) -> list[UUID]:
        await self._nodes.get(node_id)
        linked = {
            row.scene_id
            for row in await self._links.list(
                limit=None, extra=(SceneNode.node_id == node_id,)
            )
        }
        return [scene.id for scene in await self.list_scenes() if scene.id in linked]

    async def _valid_plan(self, plan: ScenePlan) -> None:
        validate_plan_shape(plan)
        for node_id in plan.outline_node_ids:
            await self._nodes.get(node_id)
        for member in plan.cast:
            await self._check_card(member.character_id, "character", "cast")
        await self._check_card(plan.brief.pov_id, "character", "brief.pov_id")
        await self._check_card(plan.place_id, "place", "place_id")
        for card_id in plan.brief.extra_card_ids:
            await self._cards.get(card_id)

    async def _check_card(self, identifier: UUID | None, kind: str, field: str) -> None:
        if identifier is not None and (await self._cards.get(identifier)).kind != kind:
            raise invalid_field(f"body.{field}", "reference_missing")

    async def _set_links(self, scene_id: UUID, plan: ScenePlan) -> None:
        await self._set_node_links(scene_id, set(plan.outline_node_ids))
        await self._set_cast(scene_id, plan.cast)

    async def _set_node_links(self, scene_id: UUID, wanted: set[UUID]) -> None:
        existing = await self._links.list(
            limit=None, extra=(SceneNode.scene_id == scene_id,)
        )
        old = {row.node_id for row in existing}
        # A whole-plan save cannot unlink a tombstone the editor did not see.
        live = ProjectChildRepository(
            self.session, OutlineNode, self.project, OutlineNode.deleted_at.is_(None)
        )
        obsolete = await live.list(
            limit=None, extra=(OutlineNode.id.in_(old - wanted),)
        )
        if obsolete:
            await self._links.delete_rows(
                (SceneNode.scene_id == scene_id)
                & SceneNode.node_id.in_([row.id for row in obsolete])
            )
        for node_id in wanted - old:
            await self._links.create(scene_id=scene_id, node_id=node_id)

    async def _set_cast(self, scene_id: UUID, members: list[CastEntry]) -> None:
        old_cast = {
            row.character_id: row
            for row in await self._cast.list(
                limit=None, extra=(SceneCast.scene_id == scene_id,)
            )
        }
        wanted_cast = {member.character_id for member in members}
        obsolete_cast = await self._cards.list(
            limit=None, extra=(Entity.id.in_(old_cast.keys() - wanted_cast),)
        )
        if obsolete_cast:
            await self._cast.delete_rows(
                (SceneCast.scene_id == scene_id)
                & SceneCast.character_id.in_([row.id for row in obsolete_cast])
            )
        for member in members:
            old_member = old_cast.get(member.character_id)
            if old_member is None:
                await self._cast.create(scene_id=scene_id, **member.model_dump())
            elif old_member.note != member.note:
                await self._cast.update(old_member.id, note=member.note)

    async def _create(
        self,
        plan: ScenePlan,
        narrative_pos: int | None,
        *,
        created_at: datetime | None = None,
        deleted_at: datetime | None = None,
    ) -> Scene:
        await self._valid_plan(plan)
        scene = await self.all.create(
            **scene_values(plan, narrative_pos, created_at, deleted_at)
        )
        await self._set_links(scene.id, plan)
        return scene

    async def create(
        self, plan: ScenePlan, *, place: bool = False, before_id: UUID | None = None
    ) -> Scene:
        await self.lock()
        before = await self._layouts.snapshot()
        position = await self._placement(place=place, before_id=before_id)
        row = await self._create(plan, position)
        self.layout_changes = await self._layouts.scene_changed(
            before, row.id, act="create"
        )
        return row

    async def import_scene(
        self,
        plan: ScenePlan,
        position: int | None,
        created_at: datetime | None,
        deleted_at: datetime | None,
    ) -> Scene:
        # Import owns the newly inserted project in its enclosing transaction.
        return await self._create(
            plan, position, created_at=created_at, deleted_at=deleted_at
        )

    async def manuscript_positions(
        self,
        count: int,
        after_id: UUID | None,
    ) -> tuple[list[Scene], int, list[int]]:
        """Reserve consecutive positions while the caller holds the project lock."""
        ordered = await self._placed()
        index = len(ordered)
        if after_id is not None:
            anchor = await self.manuscript_anchor(after_id)
            index = next(i + 1 for i, row in enumerate(ordered) if row.id == anchor.id)
        lower = (ordered[index - 1].narrative_pos or 0) if index else 0
        upper = (
            (ordered[index].narrative_pos or 0)
            if index < len(ordered)
            else MAX_POSITION + 1
        )
        step = min(POSITION_GAP, (upper - lower - 1) // max(1, count))
        if not count or step:
            return (
                ordered,
                index,
                [lower + step * (offset + 1) for offset in range(count)],
            )
        if (len(ordered) + count) * POSITION_GAP > MAX_POSITION:
            raise AppError("internal_error", 500)
        for start in range(0, len(ordered), 200):
            positions = {
                scene.id: (offset + 1 + (count if offset >= index else 0))
                * POSITION_GAP
                for offset, scene in enumerate(ordered[start : start + 200], start)
            }
            await self.all.update_many(
                positions, narrative_pos=case(positions, value=Scene.id)
            )
        return (
            ordered,
            index,
            [(index + offset + 1) * POSITION_GAP for offset in range(count)],
        )

    async def manuscript_anchor(self, after_id: UUID) -> Scene:
        anchor = await self.live.get(after_id)
        if anchor.narrative_pos is None:
            raise invalid_field("body.choices.after_scene_id", "reference_missing")
        return anchor

    async def scenes_with_manuscript_links(self, scene_ids: list[UUID]) -> set[UUID]:
        linked: set[UUID] = set()
        for start in range(0, len(scene_ids), 200):
            batch = scene_ids[start : start + 200]
            cast = await self._cast.list(
                limit=None, extra=(SceneCast.scene_id.in_(batch),)
            )
            nodes = await self._links.list(
                limit=None, extra=(SceneNode.scene_id.in_(batch),)
            )
            linked.update(row.scene_id for row in cast)
            linked.update(row.scene_id for row in nodes)
        return linked

    async def import_scenes(self, records: list[ImportedScene]) -> list[Scene]:
        """Bulk-create scene plans in the new project's import transaction."""
        if not records:
            return []
        # Imported references were resolved against this copy's validated
        # outline and cards. Check duplicate links before inserting new rows.
        for record in records:
            validate_plan_shape(record.plan)
        scenes = await self.all.create_many(
            [
                scene_values(row.plan, row.position, row.created_at, row.deleted_at)
                for row in records
            ]
        )
        await self._links.create_many(
            [
                {"scene_id": scene.id, "node_id": node_id}
                for scene, row in zip(scenes, records, strict=True)
                for node_id in row.plan.outline_node_ids
            ]
        )
        await self._cast.create_many(
            [
                {"scene_id": scene.id, **member.model_dump()}
                for scene, row in zip(scenes, records, strict=True)
                for member in row.plan.cast
            ]
        )
        return scenes

    async def create_from_node(self, node_id: UUID) -> Scene:
        await self.lock()
        before = await self._layouts.snapshot()
        node = await self._nodes.get(node_id)
        outline = [row.id for row in await self._outline_order()]
        earlier = set(outline[: outline.index(node_id) + 1])
        linked = await self._links.list(
            limit=None, extra=(SceneNode.node_id.in_(earlier),)
        )
        eligible = {row.scene_id for row in linked}
        ordered = await self._placed()
        anchors = [index for index, scene in enumerate(ordered) if scene.id in eligible]
        position = await self._allocate(ordered, anchors[-1] + 1 if anchors else 0)
        card_ids = {UUID(value) for value in node.entity_ids}
        cast = [
            CastEntry(character_id=row.id)
            for row in await self._cards.list(
                limit=None, extra=(Entity.id.in_(card_ids), Entity.kind == "character")
            )
        ]
        row = await self._create(
            ScenePlan(title=node.title, cast=cast, outline_node_ids=[node.id]),
            position,
        )
        self.layout_changes = await self._layouts.scene_changed(
            before, row.id, act="create"
        )
        return row

    async def _placed(self, *, excluding: UUID | None = None) -> list[Scene]:
        return await self.all.list(
            limit=None,
            extra=(Scene.narrative_pos.is_not(None), Scene.id != excluding),
            order_by=(Scene.narrative_pos.asc(), Scene.id.asc()),
        )

    async def _allocate(self, ordered: list[Scene], index: int) -> int:
        def position(item: int) -> int:
            value = ordered[item].narrative_pos
            assert value is not None
            return value

        lower = position(index - 1) if index else 0
        upper = position(index) if index < len(ordered) else MAX_POSITION + 1
        if index == len(ordered) and lower + POSITION_GAP < upper:
            return lower + POSITION_GAP
        if upper - lower > 1:
            return lower + (upper - lower) // 2
        if (len(ordered) + 1) * POSITION_GAP > MAX_POSITION:
            raise AppError("internal_error", 500)
        # Tombstones participate so a restored scene returns to its original place.
        for offset, scene in enumerate(ordered):
            new_position = (offset + 1 + (offset >= index)) * POSITION_GAP
            await self.all.update(scene.id, narrative_pos=new_position)
        return (index + 1) * POSITION_GAP

    async def move(
        self,
        scene_id: UUID,
        revision: int,
        *,
        place: bool,
        before_id: UUID | None = None,
    ) -> Scene:
        await self.lock()
        scene = await self.live.get(scene_id, for_update=True)
        check_revision(scene.revision, revision)
        before = await self._layouts.snapshot()
        position = await self._placement(
            place=place, before_id=before_id, excluding=scene_id
        )
        row = await self.live.update(
            scene_id,
            narrative_pos=position,
            revision=revision + 1,
            updated_at=utc_now(),
        )
        self.layout_changes = await self._layouts.scene_changed(
            before, row.id, act="move"
        )
        return row

    async def _placement(
        self, *, place: bool, before_id: UUID | None, excluding: UUID | None = None
    ) -> int | None:
        if before_id is not None and (not place or before_id == excluding):
            raise invalid_field("body.before_id", "reference_missing")
        if not place:
            return None
        ordered = await self._placed(excluding=excluding)
        index = len(ordered)
        if before_id is not None:
            anchor = await self.live.get(before_id)
            if anchor.narrative_pos is None:
                raise invalid_field("body.before_id", "reference_missing")
            index = next(i for i, row in enumerate(ordered) if row.id == before_id)
        return await self._allocate(ordered, index)

    async def update_plan(
        self, scene_id: UUID, revision: int, plan: ScenePlan
    ) -> Scene:
        changes = ScenePlanPatch.model_validate(plan.model_dump(), context=STORED_TEXT)
        return await self.patch_plan(scene_id, revision, changes)

    async def patch_plan(
        self, scene_id: UUID, revision: int, changes: ScenePlanPatch
    ) -> Scene:
        await self.lock()
        scene = await self.live.get(scene_id, for_update=True)
        check_revision(scene.revision, revision)
        fields = changes.model_fields_set - {"revision"}
        if not fields:
            return scene
        plan = ScenePlan(
            title=changes.title or scene.title,
            place_id=changes.place_id,
            brief=changes.brief or SceneBrief(),
            cast=changes.cast or [],
            outline_node_ids=changes.outline_node_ids or [],
        )
        await self._valid_plan(plan)
        if fields & {"brief", "place_id"}:
            plan = await self._preserve_hidden_cards(scene, plan)
        if "outline_node_ids" in fields:
            await self._set_node_links(scene_id, set(plan.outline_node_ids))
        if "cast" in fields:
            await self._set_cast(scene_id, plan.cast)
        values = plan.model_dump(include=fields - {"cast", "outline_node_ids"})
        if changes.brief is not None:
            previous = SceneBrief.model_validate(scene.brief, context=STORED_TEXT)
            brief_fields = changes.brief.model_fields_set
            stored_brief = previous.model_dump(mode="json")
            stored_brief.update(
                plan.brief.model_dump(mode="json", include=brief_fields)
            )
            values["brief"] = stored_brief
        return await self.live.update(
            scene_id, **values, revision=revision + 1, updated_at=utc_now()
        )

    async def _preserve_hidden_cards(self, scene: Scene, plan: ScenePlan) -> ScenePlan:
        previous = SceneBrief.model_validate(scene.brief, context=STORED_TEXT)
        ids = set(previous.extra_card_ids)
        ids.update(
            value for value in (scene.place_id, previous.pov_id) if value is not None
        )
        visible = {
            card.id
            for card in await self._cards.list(limit=None, extra=(Entity.id.in_(ids),))
        }
        missing = ids - visible
        place = (
            plan.place_id
            if plan.place_id is not None or scene.place_id not in missing
            else scene.place_id
        )
        pov = plan.brief.pov_id
        if pov is None and previous.pov_id in missing:
            pov = previous.pov_id
        extra = plan.brief.extra_card_ids
        if extra == [value for value in previous.extra_card_ids if value in visible]:
            extra = previous.extra_card_ids
        else:
            extra = [
                *extra,
                *(value for value in previous.extra_card_ids if value in missing),
            ]
        brief = plan.brief.model_copy(update={"pov_id": pov, "extra_card_ids": extra})
        return plan.model_copy(update={"place_id": place, "brief": brief})

    async def delete(self, scene_id: UUID, revision: int) -> None:
        await self.lock()
        scene = await self.live.get(scene_id, for_update=True)
        check_revision(scene.revision, revision)
        before = await self._layouts.snapshot()
        now = utc_now()
        await self.live.update(
            scene_id, deleted_at=now, updated_at=now, revision=revision + 1
        )
        self.layout_changes = await self._layouts.scene_changed(
            before, scene_id, act="delete"
        )

    async def restore(self, scene_id: UUID, *, revision: int | None = None) -> Scene:
        await self.lock()
        scene = await self.trash.get(scene_id, for_update=True)
        if revision is not None:
            check_revision(scene.revision, revision)
        before = await self._layouts.snapshot()
        row = await self.trash.update(
            scene_id, deleted_at=None, updated_at=utc_now(), revision=scene.revision + 1
        )
        self.layout_changes = await self._layouts.scene_changed(
            before, scene_id, act="restore"
        )
        return row

    async def set_budget(self, scene_id: UUID, budget_nusd: int | None) -> Scene:
        await self.lock()
        return await self.live.update(
            scene_id, budget_nusd=budget_nusd, updated_at=utc_now()
        )

    async def save_writing(self, data: Writing) -> Writing:
        project = await self.lock()
        current = Writing.model_validate(project.writing, context=STORED_TEXT)
        check_revision(current.revision, data.revision)
        result = data.model_copy(update={"revision": data.revision + 1})
        await project_repository(self.session, project.owner_id).update(
            project.id, writing=result.model_dump(mode="json"), updated_at=utc_now()
        )
        return result
