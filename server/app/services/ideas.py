from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.user_text import UserText
from app.db.base import utc_now
from app.db.models.ideas import Idea
from app.db.models.projects import Project
from app.db.session import WriteSessions
from app.services.projects import (
    ProjectChildRepository,
    project_repository,
    project_writer,
)
from app.services.tags import TagList, normalize_tags

type IdeaText = Annotated[UserText, Field(min_length=1, max_length=4000)]
type IdeaStatus = Literal["loose", "discarded"]
type StatusFilter = Literal["loose", "discarded", "all"]


class IdeaFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: IdeaText | None = None
    tags: TagList | None = None

    @field_validator("text")
    @classmethod
    def require_text(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("Idea text cannot be null")
        return value

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str] | None) -> list[str]:
        if value is None:
            raise ValueError("Idea tags cannot be null")
        return normalize_tags(value)


class IdeaCreate(IdeaFields):
    text: IdeaText
    tags: TagList = Field(default_factory=list)


class IdeaPatch(IdeaFields):
    status: IdeaStatus | None = None

    @field_validator("status")
    @classmethod
    def require_status(cls, value: IdeaStatus | None) -> IdeaStatus:
        if value is None:
            raise ValueError("Idea status cannot be null")
        return value


class IdeaStore:
    def __init__(
        self, session: AsyncSession, project: Project, *, locked: bool = False
    ) -> None:
        self._ideas = ProjectChildRepository(
            session, Idea, project, Idea.deleted_at.is_(None)
        )
        self._trash = ProjectChildRepository(
            session, Idea, project, Idea.deleted_at.is_not(None)
        )
        self._locked = locked

    @classmethod
    async def for_project(
        cls, session: AsyncSession, owner: UUID, project_id: UUID
    ) -> "IdeaStore":
        project = await project_repository(session, owner).get(project_id)
        return cls(session, project)

    def _require_lock(self) -> None:
        if not self._locked or not self._ideas.session.in_transaction():
            raise RuntimeError("Idea writes require a project lock")

    async def get(self, idea_id: UUID) -> Idea:
        return await self._ideas.get(idea_id)

    async def create(
        self,
        data: IdeaCreate,
        *,
        status: IdeaStatus = "loose",
        created_at: datetime | None = None,
    ) -> Idea:
        self._require_lock()
        timestamps = {"created_at": created_at} if created_at is not None else {}
        return await self._ideas.create(
            **data.model_dump(), status=status, **timestamps
        )

    async def update(self, idea_id: UUID, data: IdeaPatch) -> Idea:
        self._require_lock()
        changes = data.model_dump(exclude_unset=True)
        if changes:
            changes["updated_at"] = utc_now()
        return await self._ideas.update(idea_id, **changes)

    async def delete(self, idea_id: UUID) -> None:
        self._require_lock()
        now = utc_now()
        await self._ideas.soft_delete(idea_id, deleted_at=now, updated_at=now)

    async def restore(self, idea_id: UUID) -> Idea:
        self._require_lock()
        return await self._trash.update(idea_id, deleted_at=None, updated_at=utc_now())

    async def list_ideas(
        self,
        status: StatusFilter,
        tags: list[str],
        q: str,
        offset: int,
        limit: int,
        *,
        deleted: bool = False,
    ) -> list[Idea]:
        filters: tuple[ColumnElement[bool], ...] = (
            () if status == "all" else (Idea.status == status,)
        )
        repo = self._trash if deleted else self._ideas
        order = (Idea.deleted_at.desc(), Idea.id.desc()) if deleted else ()
        if not tags and not q:
            return await repo.list(
                offset=offset,
                limit=limit,
                extra=filters,
                newest_first=True,
                order_by=order,
            )

        needle = q.casefold()
        required_tags = {tag.casefold() for tag in tags}
        matches: list[Idea] = []
        start = 0
        while True:
            rows = await repo.list(
                offset=start,
                limit=200,
                extra=filters,
                newest_first=True,
                order_by=order,
            )
            for row in rows:
                if needle in row.text.casefold() and required_tags.issubset(
                    tag.casefold() for tag in row.tags
                ):
                    if offset:
                        offset -= 1
                    else:
                        matches.append(row)
                        if len(matches) == limit:
                            return matches
            if len(rows) < 200:
                return matches
            start += len(rows)

    async def tag_counts(self) -> list[tuple[str, int]]:
        labels: dict[str, str] = {}
        counts: dict[str, int] = {}
        for row in await self._ideas.list(limit=None):
            for tag in row.tags:
                key = tag.casefold()
                labels.setdefault(key, tag)
                counts[key] = counts.get(key, 0) + 1
        return [
            (labels[key], counts[key])
            for key in sorted(counts, key=lambda key: (-counts[key], key))
        ]


@asynccontextmanager
async def idea_writer(
    factory: WriteSessions, owner: UUID, project_id: UUID
) -> AsyncIterator[IdeaStore]:
    async with project_writer(factory, owner, project_id) as (session, project):
        yield IdeaStore(session, project, locked=True)
