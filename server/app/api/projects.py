from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from app.core.auth import CurrentUser
from app.db.base import utc_now
from app.db.models import ProjectRule
from app.db.session import SessionDependency
from app.services.project_data import (
    ProjectCreate,
    ProjectPatch,
    ProjectRuleCreate,
    ProjectRulePatch,
    ReviewCheck,
)
from app.services.project_settings import ProjectSettings
from app.services.projects import (
    ProjectChildRepository,
    load_project_settings,
    project_children,
    project_repository,
)

router = APIRouter(prefix="/api/projects")
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=2**31 - 1)]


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
    return await load_project_settings(session, user.id, project_id)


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
