from collections.abc import AsyncIterator, Callable, Iterable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import AppError
from app.core.user_text import STORED_TEXT
from app.db.base import utc_now
from app.db.models.assist import AssistAdoption
from app.db.models.entities import Entity, EntityRevision
from app.db.models.projects import Project
from app.db.session import WriteSessions
from app.services.assist.adoption_records import project_adoptions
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
from app.services.projects import (
    ProjectChildRepository,
    project_repository,
    project_writer,
)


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


def replace_entity_links(
    data: EntityData,
    resolve: Callable[[UUID, str], UUID | None],
) -> EntityData:
    if isinstance(data, CharacterData):
        relations = []
        for index, relation in enumerate(data.relations):
            target = resolve(relation.entity_id, f"relations.{index}.entity_id")
            if target is not None:
                relations.append(relation.model_copy(update={"entity_id": target}))
        return data.model_copy(update={"relations": relations})
    if isinstance(data, PlaceData) and data.parent_place_id is not None:
        return data.model_copy(
            update={
                "parent_place_id": resolve(data.parent_place_id, "parent_place_id"),
            }
        )
    if isinstance(data, ItemData) and data.initial_holder_id is not None:
        return data.model_copy(
            update={
                "initial_holder_id": resolve(
                    data.initial_holder_id, "initial_holder_id"
                ),
            }
        )
    return data


def stored_content(entity: Entity) -> EntityContent:
    content = EntityContent.model_validate(
        entity, from_attributes=True, context=STORED_TEXT
    )
    content.data = parse_data(content.kind, content.data, from_storage=True).model_dump(
        mode="json"
    )
    return content


def snapshot_content(row: EntityRevision) -> EntityContent:
    content = EntityContent.model_validate(row.snapshot, context=STORED_TEXT)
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
        *,
        locked: bool = False,
    ) -> None:
        self._entities = entities
        self._revisions = revisions
        self._including_deleted = including_deleted
        self._locked = locked

    @classmethod
    async def for_project(
        cls, session: AsyncSession, owner: UUID, project_id: UUID
    ) -> "EntityStore":
        project = await project_repository(session, owner).get(project_id)
        return cls.from_project(session, project)

    @classmethod
    def from_project(
        cls, session: AsyncSession, project: Project, *, locked: bool = False
    ) -> "EntityStore":
        return cls(
            ProjectChildRepository(
                session, Entity, project, Entity.deleted_at.is_(None)
            ),
            ProjectChildRepository(session, EntityRevision, project, true()),
            ProjectChildRepository(session, Entity, project, true()),
            locked=locked,
        )

    def _require_lock(self) -> None:
        if not self._locked or not self._entities.session.in_transaction():
            raise RuntimeError("Entity writes require a project lock")

    async def get(self, entity_id: UUID) -> Entity:
        return await self._entities.get(entity_id)

    async def delete(self, entity_id: UUID, *, revision: int | None = None) -> None:
        self._require_lock()
        if revision is not None:
            await self.checked(entity_id, revision)
        now = utc_now()
        await self._entities.soft_delete(entity_id, deleted_at=now, updated_at=now)

    async def undo_remove_cards(self, ids: Iterable[UUID]) -> None:
        self._require_lock()
        now = utc_now()
        await self._entities.update_many(ids, deleted_at=now, updated_at=now)

    async def list_entities(
        self,
        kind: EntityKind | None,
        q: str | None,
        offset: int,
        limit: int,
        *,
        deleted: bool = False,
    ) -> list[Entity]:
        filters: tuple[ColumnElement[bool], ...] = (
            (Entity.kind == kind,) if kind else ()
        )
        if not q and not deleted:
            return await self._entities.list(offset=offset, limit=limit, extra=filters)
        repo = self._including_deleted if deleted else self._entities
        order = (Entity.deleted_at.desc(), Entity.id.desc()) if deleted else ()
        if deleted:
            filters = (*filters, Entity.deleted_at.is_not(None))
        columns = (
            Entity.id,
            Entity.project_id,
            Entity.kind,
            Entity.name,
            Entity.revision,
            Entity.deleted_at,
        )
        search_columns = (*columns, Entity.aliases) if q else columns
        options = (load_only(*search_columns, raiseload=True),) if deleted else ()

        # Search individual values with the same Unicode case folding on both engines.
        matched: list[Entity] = []
        needle = (q or "").casefold()
        start = 0
        while len(matched) < limit:
            rows = await repo.list(
                offset=start, limit=200, extra=filters, order_by=order, options=options
            )
            # Read the reports after the tombstones so a concurrent undo cannot
            # expose a card from a deletion whose report we read too early.
            excluded = await self._undo_removed_ids() if deleted and rows else set()
            for row in rows:
                if row.id not in excluded and (
                    not needle
                    or any(
                        needle in value.casefold() for value in (row.name, *row.aliases)
                    )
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

    async def _undo_removed_ids(self) -> set[UUID]:
        repo = project_adoptions(
            self._entities.session, self._entities.owner_id, self._entities.project_id
        )
        records = await repo.list(
            limit=None,
            extra=(AssistAdoption.undone_at.is_not(None),),
            options=(load_only(AssistAdoption.undo_report, raiseload=True),),
        )
        removed: set[UUID] = set()
        for record in records:
            ids = (record.undo_report or {}).get("removed_entity_ids")
            if isinstance(ids, list):
                removed.update(UUID(value) for value in ids)
        return removed

    async def resolve(self, data: EntityData) -> dict[str, object]:
        refs = list(references(data))
        output = data.model_dump(mode="json")
        if not refs:
            return output
        targets = {
            row.id: row.kind
            for row in await self._entities.list(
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
        check_place_cycle: bool = True,
        existing_targets: frozenset[UUID] = frozenset(),
    ) -> None:
        repo = self._including_deleted if restore else self._entities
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
            if check_place_cycle and isinstance(data, PlaceData):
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
            if data.parent_place_id in seen:
                raise invalid_field("body.data.parent_place_id", "reference_cycle")
            try:
                current = await self._entities.get(data.parent_place_id)
            except AppError as exc:
                if exc.code != "not_found":
                    raise
                return

    async def create(self, content: EntityContent) -> Entity:
        self._require_lock()
        data = content.validated_data()
        await self.validate_references(data)
        snapshot = content.model_dump(mode="json")
        snapshot["data"] = data.model_dump(mode="json")
        entity = await self._entities.create(**snapshot, revision=1)
        await self._record(entity, snapshot, None)
        return entity

    async def stage_import(
        self,
        entries: Iterable[tuple[UUID, EntityContent, int, datetime | None]],
    ) -> list[Entity]:
        """Stage all cards so links in the bundle can point forward."""
        self._require_lock()
        values = []
        for identifier, content, revision, created_at in entries:
            snapshot = content.model_dump(mode="json")
            snapshot["data"] = content.validated_data().model_dump(mode="json")
            values.append(
                {
                    **snapshot,
                    "id": identifier,
                    "revision": revision,
                    "created_at": created_at,
                }
            )
        return await self._entities.create_many(values)

    async def add_import_revisions(
        self,
        entries: Iterable[tuple[UUID, EntityContent, int, str | None, datetime | None]],
    ) -> None:
        self._require_lock()
        await self._revisions.create_many(
            [
                {
                    "entity_id": entity_id,
                    "revision": revision,
                    "snapshot": snapshot.model_dump(mode="json"),
                    "note": note,
                    "created_at": created_at,
                }
                for entity_id, snapshot, revision, note, created_at in entries
            ]
        )

    async def _record(
        self, entity: Entity, snapshot: dict[str, object], note: str | None
    ) -> None:
        await self._revisions.create(
            entity_id=entity.id, revision=entity.revision, snapshot=snapshot, note=note
        )

    async def replace(
        self,
        entity: Entity,
        content: EntityContent,
        note: str | None,
        *,
        restore: bool = False,
        data_supplied: bool = True,
    ) -> Entity:
        self._require_lock()
        if content.kind != entity.kind:
            raise invalid_field("body.kind", "immutable")
        stored = stored_content(entity)
        previous = stored.model_dump(mode="json")
        snapshot = content.model_dump(mode="json")
        data = content.validated_data(from_storage=restore or not data_supplied)
        snapshot["data"] = data.model_dump(mode="json")
        if not restore and previous == snapshot:
            return entity
        if restore:
            await self.validate_references(data, entity.id, restore=True)
        elif previous["data"] != snapshot["data"]:
            # Target identity survives label changes and list reordering.
            previous_data = parse_data(stored.kind, stored.data, from_storage=True)
            existing_targets = frozenset(ref.id for ref in references(previous_data))
            await self.validate_references(
                data, entity.id, existing_targets=existing_targets
            )
        return await self._save_revision(entity, snapshot, note)

    async def restore_deleted(
        self, entity_id: UUID, *, revision: int | None = None
    ) -> Entity:
        self._require_lock()
        entity = await self._including_deleted.get(entity_id)
        if entity.deleted_at is None or entity_id in await self._undo_removed_ids():
            raise AppError("not_found", 404)
        if revision is not None:
            self._check_revision(entity, revision)
        content = stored_content(entity)
        data = content.validated_data(from_storage=True)
        if isinstance(data, PlaceData) and data.parent_place_id is not None:
            parent_id = data.parent_place_id
            if parent_id == entity.id:
                raise invalid_field("body.data.parent_place_id", "reference_cycle")
            parents = await self._entities.list(
                limit=1, extra=(Entity.id == parent_id,)
            )
            if parents:
                await self.check_place_chain(parents[0], entity.id)
        return await self._save_revision(
            entity, content.model_dump(mode="json"), None, undelete=True
        )

    async def _save_revision(
        self,
        entity: Entity,
        snapshot: dict[str, object],
        note: str | None,
        *,
        undelete: bool = False,
    ) -> Entity:
        if entity.revision == 2**31 - 1:
            raise AppError("entity.revision_limit", 409)
        repo = self._including_deleted if undelete else self._entities
        changes = {"deleted_at": None} if undelete else snapshot
        updated = await repo.update(
            entity.id, **changes, revision=entity.revision + 1, updated_at=utc_now()
        )
        await self._record(updated, snapshot, note)
        return updated

    async def checked(self, entity_id: UUID, revision: int) -> Entity:
        entity = await self._entities.get(entity_id)
        self._check_revision(entity, revision)
        return entity

    @staticmethod
    def _check_revision(entity: Entity, revision: int) -> None:
        if entity.revision != revision:
            raise AppError(
                "revision_conflict", 409, {"current_revision": entity.revision}
            )

    async def history(
        self, entity_id: UUID, offset: int, limit: int
    ) -> list[EntityRevision]:
        await self._entities.get(entity_id)
        return await self._revisions.list(
            offset=offset,
            limit=limit,
            extra=(EntityRevision.entity_id == entity_id,),
            order_by=(EntityRevision.revision.desc(),),
        )

    async def historical(self, entity_id: UUID, revision: int) -> EntityRevision:
        await self._entities.get(entity_id)
        rows = await self._revisions.list(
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
        output = {
            **content.model_dump(mode="json"),
            "id": entity.id,
            "project_id": entity.project_id,
            "revision": entity.revision,
            "created_at": entity.created_at,
            "updated_at": entity.updated_at,
            "data": await self.resolve(data),
        }
        if entity.deleted_at is not None:
            output["deleted_at"] = entity.deleted_at
        return output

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
    factory: WriteSessions, owner: UUID, project_id: UUID
) -> AsyncIterator[EntityStore]:
    async with project_writer(factory, owner, project_id) as (session, project):
        yield EntityStore.from_project(session, project, locked=True)
