from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.projects import Limit, Offset
from app.core.auth import CurrentUser
from app.core.user_text import STORED_TEXT, UserJsonObject, UserText
from app.db.models.entities import EntityRevision
from app.db.session import SessionDependency
from app.services.entities import (
    EntityStore,
    entity_writer,
    snapshot_content,
    stored_content,
)
from app.services.entity_data import (
    AliasList,
    CardText,
    EntityContent,
    EntityKind,
    Note,
    Provenance,
    RevisionNumber,
    ShortText,
    SourceList,
    StrictFields,
    entity_validation_error,
)

router = APIRouter(prefix="/api/projects/{project_id}/entities")
RevisionPath = Annotated[int, Path(ge=1, le=2**31 - 1)]
RevisionQuery = Annotated[int | None, Query(ge=1, le=2**31 - 1)]


class CitationOutput(BaseModel):
    title: str
    locator: str | None
    url: str | None


class EntitySnapshot(BaseModel):
    kind: EntityKind
    name: str
    aliases: list[str]
    summary: str | None
    data: dict[str, object]
    provenance: Provenance | None
    sources: list[CitationOutput]
    secret: bool


class EntityOutput(EntitySnapshot):
    id: UUID
    project_id: UUID
    revision: int
    created_at: datetime
    updated_at: datetime


class DeletedEntityOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    kind: EntityKind
    name: str
    revision: int
    deleted_at: datetime


class EntityRevisionOutput(BaseModel):
    revision: int
    note: str | None
    created_at: datetime


class EntityRevisionDetail(EntityRevisionOutput):
    snapshot: EntitySnapshot


class RevisionRequest(StrictFields):
    revision: RevisionNumber


class EntityPatch(RevisionRequest):
    name: ShortText | None = None
    aliases: AliasList | None = None
    summary: CardText | None = None
    data: UserJsonObject | None = None
    provenance: Provenance | None = None
    sources: SourceList | None = None
    secret: Annotated[bool, Field(strict=True)] | None = None
    note: Note | None = None

    @field_validator("name", "aliases", "data", "sources", "secret")
    @classmethod
    def required_if_supplied(cls, value: object) -> object:
        if value is None:
            raise ValueError("Field cannot be null")
        return value


async def read_store(
    project_id: UUID, user: CurrentUser, session: SessionDependency
) -> EntityStore:
    return await EntityStore.for_project(session, user.id, project_id)


async def write_store(
    project_id: UUID, user: CurrentUser, request: Request, session: SessionDependency
) -> AsyncIterator[EntityStore]:
    await session.commit()
    factory: async_sessionmaker[AsyncSession] = request.app.state.write_session_factory
    async with entity_writer(factory, user.id, project_id) as store:
        yield store


ReadStore = Annotated[EntityStore, Depends(read_store)]
WriteStore = Annotated[EntityStore, Depends(write_store, scope="function")]


@router.get("", response_model=list[DeletedEntityOutput | EntityOutput])
async def list_entities(
    store: ReadStore,
    kind: EntityKind | None = None,
    q: Annotated[UserText | None, Query(max_length=200)] = None,
    offset: Offset = 0,
    limit: Limit = 50,
    deleted: bool = False,
) -> list[DeletedEntityOutput] | list[dict[str, object]]:
    rows = await store.list_entities(kind, q, offset, limit, deleted=deleted)
    if deleted:
        return [DeletedEntityOutput.model_validate(row) for row in rows]
    return [await store.output(row) for row in rows]


@router.post("", status_code=201, response_model=EntityOutput)
async def create_entity(data: EntityContent, store: WriteStore) -> dict[str, object]:
    return await store.output(await store.create(data))


@router.get("/{entity_id}", response_model=EntityOutput)
async def get_entity(entity_id: UUID, store: ReadStore) -> dict[str, object]:
    return await store.output(await store.get(entity_id))


@router.patch("/{entity_id}", response_model=EntityOutput)
async def change_entity(
    entity_id: UUID, data: EntityPatch, store: WriteStore
) -> dict[str, object]:
    entity = await store.checked(entity_id, data.revision)
    changes = data.model_dump(
        mode="json", exclude_unset=True, exclude={"revision", "note"}
    )
    current = stored_content(entity)
    # Revalidate merged fields so PATCH enforces the same shape as create.
    try:
        updated = EntityContent.model_validate(
            {**current.model_dump(mode="json"), **changes}, context=STORED_TEXT
        )
    except ValidationError as exc:
        raise entity_validation_error(exc, "body") from None
    return await store.output(
        await store.replace(entity, updated, data.note, data_supplied="data" in changes)
    )


@router.delete("/{entity_id}", status_code=204)
async def delete_entity(
    entity_id: UUID, store: WriteStore, revision: RevisionQuery = None
) -> None:
    await store.delete(entity_id, revision=revision)


@router.post("/{entity_id}/restore", response_model=EntityOutput)
async def restore_entity(
    entity_id: UUID, store: WriteStore, revision: RevisionQuery = None
) -> dict[str, object]:
    return await store.output(await store.restore_deleted(entity_id, revision=revision))


def revision_metadata(row: EntityRevision) -> dict[str, object]:
    return {"revision": row.revision, "note": row.note, "created_at": row.created_at}


@router.get("/{entity_id}/revisions", response_model=list[EntityRevisionOutput])
async def list_revisions(
    entity_id: UUID, store: ReadStore, offset: Offset = 0, limit: Limit = 50
) -> list[dict[str, object]]:
    return [
        revision_metadata(row) for row in await store.history(entity_id, offset, limit)
    ]


@router.get("/{entity_id}/revisions/{revision}", response_model=EntityRevisionDetail)
async def get_revision(
    entity_id: UUID, revision: RevisionPath, store: ReadStore
) -> dict[str, object]:
    row = await store.historical(entity_id, revision)
    return {**revision_metadata(row), "snapshot": await store.snapshot_output(row)}


@router.post("/{entity_id}/revisions/{revision}/restore", response_model=EntityOutput)
async def restore_revision(
    entity_id: UUID, revision: RevisionPath, data: RevisionRequest, store: WriteStore
) -> dict[str, object]:
    entity = await store.checked(entity_id, data.revision)
    row = await store.historical(entity_id, revision)
    content = snapshot_content(row)
    return await store.output(await store.replace(entity, content, None, restore=True))
