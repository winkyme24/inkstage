import re
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.auth import CurrentUser
from app.core.ownership import OwnedRepository
from app.db.base import utc_now
from app.db.models.projects import Project
from app.db.session import SessionDependency

router = APIRouter(prefix="/api/projects")
Name = Annotated[str, Field(min_length=1, max_length=200)]
Language = Annotated[str, Field(min_length=1, max_length=255)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=2**31 - 1)]
LANGUAGE_TAG = re.compile(
    r"(?:(?:[a-z]{2,3}(?:-[a-z]{3}){0,3}|[a-z]{4,8})"
    r"(?:-[a-z]{4})?(?:-(?:[a-z]{2}|[0-9]{3}))?"
    r"(?:-(?:[a-z0-9]{5,8}|[0-9][a-z0-9]{3}))*"
    r"(?:-[0-9a-wy-z](?:-[a-z0-9]{2,8})+)*"
    r"(?:-x(?:-[a-z0-9]{1,8})+)?|x(?:-[a-z0-9]{1,8})+)",
    re.IGNORECASE | re.ASCII,
)
GRANDFATHERED = frozenset(
    {
        "en-gb-oed",
        "i-ami",
        "i-bnn",
        "i-default",
        "i-enochian",
        "i-hak",
        "i-klingon",
        "i-lux",
        "i-mingo",
        "i-navajo",
        "i-pwn",
        "i-tao",
        "i-tay",
        "i-tsu",
        "sgn-be-fr",
        "sgn-be-nl",
        "sgn-ch-de",
        "art-lojban",
        "cel-gaulish",
        "no-bok",
        "no-nyn",
        "zh-guoyu",
        "zh-hakka",
        "zh-min",
        "zh-min-nan",
        "zh-xiang",
    }
)


class ProjectPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name | None = None
    writing_language: Language | None = None

    @field_validator("writing_language")
    @classmethod
    def validate_language(cls, value: str | None) -> str | None:
        if value is not None and (
            not LANGUAGE_TAG.fullmatch(value) and value.lower() not in GRANDFATHERED
        ):
            raise ValueError("Expected a BCP 47 language tag")
        return value

    @model_validator(mode="after")
    def forbid_null_updates(self) -> "ProjectPatch":
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Project fields cannot be null")
        return self


class ProjectCreate(ProjectPatch):
    name: Name
    writing_language: Language


class ProjectOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    writing_language: str
    created_at: datetime
    updated_at: datetime


def project_repository(
    session: SessionDependency,
    user: CurrentUser,
) -> OwnedRepository[Project]:
    return OwnedRepository(session, Project, user.id, Project.deleted_at.is_(None))


@router.get("")
async def list_projects(
    user: CurrentUser,
    session: SessionDependency,
    offset: Offset = 0,
    limit: Limit = 50,
) -> list[ProjectOutput]:
    return [
        ProjectOutput.model_validate(row)
        for row in await project_repository(session, user).list(
            offset=offset, limit=limit
        )
    ]


@router.post("", status_code=201)
async def create_project(
    data: ProjectCreate,
    user: CurrentUser,
    session: SessionDependency,
) -> ProjectOutput:
    row = await project_repository(session, user).create(**data.model_dump())
    return ProjectOutput.model_validate(row)


@router.get("/{identifier}")
async def get_project(
    identifier: UUID,
    user: CurrentUser,
    session: SessionDependency,
) -> ProjectOutput:
    return ProjectOutput.model_validate(
        await project_repository(session, user).get(identifier)
    )


@router.patch("/{identifier}")
async def update_project(
    identifier: UUID,
    data: ProjectPatch,
    user: CurrentUser,
    session: SessionDependency,
) -> ProjectOutput:
    values = data.model_dump(exclude_unset=True)
    if values:
        values["updated_at"] = utc_now()
    row = await project_repository(session, user).update(identifier, **values)
    return ProjectOutput.model_validate(row)


@router.delete("/{identifier}", status_code=204)
async def delete_project(
    identifier: UUID,
    user: CurrentUser,
    session: SessionDependency,
) -> None:
    now = utc_now()
    await project_repository(session, user).soft_delete(
        identifier,
        deleted_at=now,
        updated_at=now,
    )
