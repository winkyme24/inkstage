from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import AppError
from app.db.base import utc_now
from app.db.models.entities import Entity, EntityRevision
from app.services.entity_data import (
    CharacterData,
    EntityContent,
    EntityData,
    EntityKind,
    ItemData,
    PlaceData,
    character_brief,
    invalid_field,
    parse_data,
)
from app.services.projects import ProjectChildRepository, project_repository


@dataclass(frozen=True)
class Reference:
    id: UUID
    kinds: tuple[EntityKind, ...]
    field: str


def references(data: EntityData) -> Iterator[Reference]:
    if isinstance(data, CharacterData):
        for i, relation in enumerate(data.relations):
            yield Reference(
                relation.entity_id,
                ("character", "faction"),
                f"relations.{i}.entity_id",
            )
    elif isinstance(data, PlaceData) and data.parent_place_id is not None:
        yield Reference(data.parent_place_id, ("place",), "parent_place_id")
    elif isinstance(data, ItemData) and data.initial_holder_id is not None:
        yield Reference(
            data.initial_holder_id, ("character", "faction"), "initial_holder_id"
        )


def stored_content(entity: Entity) -> EntityContent:
    content = EntityContent.model_validate(entity, from_attributes=True)
    content.data = parse_data(content.kind, content.data, from_storage=True).model_dump(
        mode="json"
    )
    return content


def snapshot_content(row: EntityRevision) -> EntityContent:
    content = EntityContent.model_validate(row.snapshot)
    content.data = parse_data(content.kind, content.data, from_storage=True).model_dump(
        mode="json"
    )
    return content


class EntityStore:
    def __init__(
        self,
        entities: ProjectChildRepository[Entity],
        revisions: ProjectChildRepository[EntityRevision],
        including_deleted: ProjectChildRepository[Entity],
    ) -> None:
        self.entities = entities
        self.revisions = revisions
        self.including_deleted = including_deleted

    @classmethod
    async def for_project(
        cls, session: AsyncSession, owner: UUID, project_id: UUID, *, lock: bool = False
    ) -> "EntityStore":
        project = await project_repository(session, owner).get(
            project_id, for_update=lock
        )
        return cls(
            ProjectChildRepository(
                session, Entity, project, Entity.deleted_at.is_(None)
            ),
            ProjectChildRepository(session, EntityRevision, project, true()),
            ProjectChildRepository(session, Entity, project, true()),
        )

    async def list_entities(
        self, kind: EntityKind | None, q: str | None, offset: int, limit: int
    ) -> list[Entity]:
        filters: tuple[ColumnElement[bool], ...] = (
            (Entity.kind == kind,) if kind else ()
        )
        if not q:
            return await self.entities.list(offset=offset, limit=limit, extra=filters)

        # Search individual values with the same Unicode case folding on both engines.
        matched: list[Entity] = []
        needle = q.casefold()
        start = 0
        while len(matched) < limit:
            rows = await self.entities.list(offset=start, limit=200, extra=filters)
            for row in rows:
                if any(
                    needle in value.casefold() for value in (row.name, *row.aliases)
                ):
                    if offset:
                        offset -= 1
                    else:
                        matched.append(row)
                        if len(matched) == limit:
                            return matched
            if len(rows) < 200:
                break
            start += len(rows)
        return matched

    async def resolve(self, data: EntityData) -> dict[str, object]:
        refs = list(references(data))
        output = data.model_dump(mode="json")
        if not refs:
            return output
        targets = {
            row.id: row.kind
            for row in await self.entities.list(
                limit=None, extra=(Entity.id.in_({ref.id for ref in refs}),)
            )
        }
        live = {ref.id for ref in refs if targets.get(ref.id) in ref.kinds}
        if isinstance(data, CharacterData):
            output["relations"] = [
                {
                    **relation.model_dump(mode="json"),
                    **({"missing": True} if relation.entity_id not in live else {}),
                }
                for relation in data.relations
            ]
        elif isinstance(data, (PlaceData, ItemData)) and refs[0].id not in live:
            ref = refs[0]
            output[ref.field.removesuffix("_id")] = {"id": str(ref.id), "missing": True}
        return output

    async def validate_references(
        self,
        data: EntityData,
        entity_id: UUID | None = None,
        *,
        restore: bool = False,
        existing_targets: frozenset[UUID] = frozenset(),
    ) -> None:
        repo = self.including_deleted if restore else self.entities
        for ref in references(data):
            if ref.id in existing_targets:
                continue
            field = f"body.data.{ref.field}"
            try:
                target = await repo.get(ref.id)
            except AppError as exc:
                if exc.code != "not_found":
                    raise
                raise invalid_field(field, "reference_missing") from None
            if target.kind not in ref.kinds:
                raise invalid_field(field, "reference_kind")
            if isinstance(data, PlaceData):
                await self.check_place_chain(target, entity_id)

    async def check_place_chain(self, current: Entity, entity_id: UUID | None) -> None:
        seen = {entity_id} if entity_id is not None else set()
        while current.deleted_at is None:
            if current.id in seen:
                raise invalid_field("body.data.parent_place_id", "reference_cycle")
            seen.add(current.id)
            data = parse_data("place", current.data, from_storage=True)
            assert isinstance(data, PlaceData)
            if data.parent_place_id is None:
                return
            try:
                current = await self.entities.get(data.parent_place_id)
            except AppError as exc:
                if exc.code != "not_found":
                    raise
                return

    async def create(self, content: EntityContent) -> Entity:
        data = content.validated_data()
        await self.validate_references(data)
        snapshot = content.model_dump(mode="json")
        snapshot["data"] = data.model_dump(mode="json")
        entity = await self.entities.create(**snapshot, revision=1)
        await self.record(entity, snapshot, None)
        return entity

    async def record(
        self, entity: Entity, snapshot: dict[str, object], note: str | None
    ) -> None:
        await self.revisions.create(
            entity_id=entity.id, revision=entity.revision, snapshot=snapshot, note=note
        )

    async def replace(
        self,
        entity: Entity,
        content: EntityContent,
        note: str | None,
        *,
        restore: bool = False,
    ) -> Entity:
        if content.kind != entity.kind:
            raise invalid_field("body.kind", "immutable")
        stored = stored_content(entity)
        previous = stored.model_dump(mode="json")
        snapshot = content.model_dump(mode="json")
        data = content.validated_data()
        snapshot["data"] = data.model_dump(mode="json")
        if not restore and previous == snapshot:
            return entity
        if restore:
            await self.validate_references(data, entity.id, restore=True)
        elif previous["data"] != snapshot["data"]:
            # Target identity survives label changes and list reordering.
            existing_targets = frozenset(
                ref.id for ref in references(parse_data(stored.kind, stored.data))
            )
            await self.validate_references(
                data, entity.id, existing_targets=existing_targets
            )
        if entity.revision == 2**31 - 1:
            raise AppError("entity.revision_limit", 409)
        updated = await self.entities.update(
            entity.id, **snapshot, revision=entity.revision + 1, updated_at=utc_now()
        )
        await self.record(updated, snapshot, note)
        return updated

    async def checked(self, entity_id: UUID, revision: int) -> Entity:
        entity = await self.entities.get(entity_id)
        if entity.revision != revision:
            raise AppError(
                "revision_conflict", 409, {"current_revision": entity.revision}
            )
        return entity

    async def history(
        self, entity_id: UUID, offset: int, limit: int
    ) -> list[EntityRevision]:
        await self.entities.get(entity_id)
        return await self.revisions.list(
            offset=offset,
            limit=limit,
            extra=(EntityRevision.entity_id == entity_id,),
            order_by=(EntityRevision.revision.desc(),),
        )

    async def historical(self, entity_id: UUID, revision: int) -> EntityRevision:
        await self.entities.get(entity_id)
        rows = await self.revisions.list(
            limit=1,
            extra=(
                EntityRevision.entity_id == entity_id,
                EntityRevision.revision == revision,
            ),
        )
        if not rows:
            raise AppError("not_found", 404)
        return rows[0]

    async def output(self, entity: Entity) -> dict[str, object]:
        content = stored_content(entity)
        data = (
            character_brief(entity, "author")
            if content.kind == "character"
            else parse_data(content.kind, content.data, from_storage=True)
        )
        return {
            **content.model_dump(mode="json"),
            "id": entity.id,
            "project_id": entity.project_id,
            "revision": entity.revision,
            "created_at": entity.created_at,
            "updated_at": entity.updated_at,
            "data": await self.resolve(data),
        }

    async def snapshot_output(self, row: EntityRevision) -> dict[str, object]:
        content = snapshot_content(row)
        return {
            **content.model_dump(mode="json"),
            "data": await self.resolve(
                parse_data(content.kind, content.data, from_storage=True)
            ),
        }


@asynccontextmanager
async def entity_writer(
    factory: async_sessionmaker[AsyncSession], owner: UUID, project_id: UUID
) -> AsyncIterator[EntityStore]:
    async with factory.begin() as session:
        # Different places can participate in one cycle. Serialize writes to the
        # whole project, with the immediate transaction on SQLite.
        yield await EntityStore.for_project(session, owner, project_id, lock=True)
