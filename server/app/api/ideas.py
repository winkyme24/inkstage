from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.projects import Limit, Offset
from app.core.auth import CurrentUser
from app.core.user_text import UserText
from app.db.session import SessionDependency
from app.services.ideas import (
    IdeaCreate,
    IdeaPatch,
    IdeaStatus,
    IdeaStore,
    StatusFilter,
    idea_writer,
)
from app.services.tags import Tag

router = APIRouter(prefix="/api/projects/{project_id}/ideas")


class IdeaOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    text: str
    tags: list[str]
    status: IdeaStatus
    verification: dict[str, object] | None
    created_at: datetime
    updated_at: datetime


class DeletedIdeaOutput(IdeaOutput):
    deleted_at: datetime


class TagCount(BaseModel):
    tag: str
    count: int


async def read_store(
    project_id: UUID, user: CurrentUser, session: SessionDependency
) -> IdeaStore:
    return await IdeaStore.for_project(session, user.id, project_id)


async def write_store(
    project_id: UUID, user: CurrentUser, request: Request, session: SessionDependency
) -> AsyncIterator[IdeaStore]:
    await session.commit()
    factory: async_sessionmaker[AsyncSession] = request.app.state.write_session_factory
    async with idea_writer(factory, user.id, project_id) as store:
        yield store


ReadStore = Annotated[IdeaStore, Depends(read_store)]
WriteStore = Annotated[IdeaStore, Depends(write_store, scope="function")]


@router.get("")
async def list_ideas(
    request: Request,
    store: ReadStore,
    status: Annotated[StatusFilter, Query()] = "loose",
    tag: Annotated[list[Tag] | None, Query()] = None,
    q: Annotated[UserText, Query(max_length=4000)] = "",
    offset: Offset = 0,
    limit: Limit = 50,
    deleted: bool = False,
) -> list[DeletedIdeaOutput | IdeaOutput]:
    """List live ideas, or deleted ideas of all statuses when no status is given."""
    output = DeletedIdeaOutput if deleted else IdeaOutput
    if deleted and "status" not in request.query_params:
        status = "all"
    return [
        output.model_validate(row)
        for row in await store.list_ideas(
            status,
            tag or [],
            q,
            offset,
            limit,
            deleted=deleted,
        )
    ]


@router.post("", status_code=201)
async def create_idea(data: IdeaCreate, store: WriteStore) -> IdeaOutput:
    return IdeaOutput.model_validate(await store.create(data))


@router.get("/tags")
async def list_tags(store: ReadStore) -> list[TagCount]:
    return [TagCount(tag=tag, count=count) for tag, count in await store.tag_counts()]


@router.get("/{idea_id}")
async def get_idea(idea_id: UUID, store: ReadStore) -> IdeaOutput:
    return IdeaOutput.model_validate(await store.get(idea_id))


@router.patch("/{idea_id}")
async def change_idea(idea_id: UUID, data: IdeaPatch, store: WriteStore) -> IdeaOutput:
    return IdeaOutput.model_validate(await store.update(idea_id, data))


@router.delete("/{idea_id}", status_code=204)
async def delete_idea(idea_id: UUID, store: WriteStore) -> None:
    await store.delete(idea_id)


@router.post("/{idea_id}/restore")
async def restore_idea(idea_id: UUID, store: WriteStore) -> IdeaOutput:
    return IdeaOutput.model_validate(await store.restore(idea_id))
