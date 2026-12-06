import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.auth import CurrentUser
from app.db.base import utc_now
from app.db.models import ProjectRule
from app.db.session import SessionDependency
from app.services.project_settings import ProjectSettings
from app.services.projects import (
    ProjectChildRepository,
    project_children,
    project_repository,
)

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


@router.get("")
async def list_projects(
    user: CurrentUser,
    session: SessionDependency,
    offset: Offset = 0,
    limit: Limit = 50,
) -> list[ProjectOutput]:
    return [
        ProjectOutput.model_validate(row)
        for row in await project_repository(session, user.id).list(
            offset=offset, limit=limit
        )
    ]


@router.post("", status_code=201)
async def create_project(
    data: ProjectCreate,
    user: CurrentUser,
    session: SessionDependency,
) -> ProjectOutput:
    row = await project_repository(session, user.id).create(**data.model_dump())
    return ProjectOutput.model_validate(row)


@router.get("/{identifier}")
async def get_project(
    identifier: UUID,
    user: CurrentUser,
    session: SessionDependency,
) -> ProjectOutput:
    return ProjectOutput.model_validate(
        await project_repository(session, user.id).get(identifier)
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
    row = await project_repository(session, user.id).update(identifier, **values)
    return ProjectOutput.model_validate(row)


@router.delete("/{identifier}", status_code=204)
async def delete_project(
    identifier: UUID,
    user: CurrentUser,
    session: SessionDependency,
) -> None:
    now = utc_now()
    await project_repository(session, user.id).soft_delete(
        identifier,
        deleted_at=now,
        updated_at=now,
    )


@router.get("/{project_id}/settings")
async def get_project_settings(
    project_id: UUID,
    user: CurrentUser,
    session: SessionDependency,
) -> ProjectSettings:
    project = await project_repository(session, user.id).get(project_id)
    return ProjectSettings.from_storage(project.settings)


@router.put("/{project_id}/settings")
async def replace_project_settings(
    project_id: UUID,
    data: ProjectSettings,
    user: CurrentUser,
    session: SessionDependency,
) -> ProjectSettings:
    await project_repository(session, user.id).update(
        project_id, settings=data.model_dump(mode="json"), updated_at=utc_now()
    )
    return data


type ReviewCheck = Literal["logic", "setting", "knowledge", "motive", "providence"]
type RuleText = Annotated[
    str, Field(min_length=1, max_length=500, pattern=r"^[^\x00]+$")
]


class ProjectRulePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: RuleText | None = None
    applies_to: ReviewCheck | None = None

    @field_validator("text")
    @classmethod
    def require_text(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("Rule text cannot be null")
        return value


class ProjectRuleCreate(ProjectRulePatch):
    text: RuleText


class ProjectRuleOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    created_at: datetime
    text: str
    applies_to: ReviewCheck | None


async def project_rules_repository(
    project_id: UUID, user: CurrentUser, session: SessionDependency
) -> ProjectChildRepository[ProjectRule]:
    return await project_children(
        session, user.id, project_id, ProjectRule, ProjectRule.deleted_at.is_(None)
    )


ProjectRules = Annotated[
    ProjectChildRepository[ProjectRule], Depends(project_rules_repository)
]


@router.get("/{project_id}/rules")
async def list_project_rules(
    rules: ProjectRules, offset: Offset = 0, limit: Limit = 50
) -> list[ProjectRuleOutput]:
    return [
        ProjectRuleOutput.model_validate(row)
        for row in await rules.list(offset=offset, limit=limit, newest_first=True)
    ]


@router.post("/{project_id}/rules", status_code=201)
async def create_project_rule(
    data: ProjectRuleCreate, rules: ProjectRules
) -> ProjectRuleOutput:
    return ProjectRuleOutput.model_validate(await rules.create(**data.model_dump()))


@router.patch("/{project_id}/rules/{rule_id}")
async def update_project_rule(
    rule_id: UUID, data: ProjectRulePatch, rules: ProjectRules
) -> ProjectRuleOutput:
    row = await rules.update(rule_id, **data.model_dump(exclude_unset=True))
    return ProjectRuleOutput.model_validate(row)


@router.delete("/{project_id}/rules/{rule_id}", status_code=204)
async def delete_project_rule(rule_id: UUID, rules: ProjectRules) -> None:
    await rules.soft_delete(rule_id, deleted_at=utc_now())
