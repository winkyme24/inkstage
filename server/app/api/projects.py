from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.ai.router import AiRouter
from app.core.auth import CurrentUser
from app.db.base import utc_now
from app.db.models import Project, ProjectRule
from app.db.session import SessionDependency, WriteSession
from app.extensions.loader import LoadedExtension
from app.services.assist.runs import interrupt_project_runs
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
from app.services.review.runs import interrupt_project as interrupt_project_reviews
from app.services.runner import Runner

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


class DeletedProjectOutput(ProjectOutput):
    deleted_at: datetime


@router.get("")
async def list_projects(
    user: CurrentUser,
    session: SessionDependency,
    offset: Offset = 0,
    limit: Limit = 50,
    deleted: bool = False,
    newest_first: bool = False,
) -> list[DeletedProjectOutput | ProjectOutput]:
    output = DeletedProjectOutput if deleted else ProjectOutput
    order = (Project.deleted_at.desc(), Project.id.desc()) if deleted else ()
    return [
        output.model_validate(row)
        for row in await project_repository(session, user.id, deleted=deleted).list(
            offset=offset, limit=limit, order_by=order, newest_first=newest_first
        )
    ]


@router.post("", status_code=201)
async def create_project(
    data: ProjectCreate,
    user: CurrentUser,
    session: WriteSession,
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
    session: WriteSession,
) -> ProjectOutput:
    values = data.model_dump(exclude_unset=True)
    if values:
        values["updated_at"] = utc_now()
    row = await project_repository(session, user.id).update(identifier, **values)
    return ProjectOutput.model_validate(row)


@router.delete("/{identifier}", status_code=204)
async def delete_project(
    identifier: UUID,
    request: Request,
    user: CurrentUser,
    session: WriteSession,
) -> None:
    now = utc_now()
    await project_repository(session, user.id).soft_delete(
        identifier,
        deleted_at=now,
        updated_at=now,
    )
    ai: AiRouter = request.app.state.ai
    interrupted = await interrupt_project_runs(
        session, user.id, identifier, payers=ai.meter.payers
    )
    interrupted.extend(
        await interrupt_project_reviews(
            session,
            user.id,
            identifier,
            payers=ai.meter.payers,
        )
    )
    extensions: tuple[LoadedExtension, ...] = request.app.state.extensions
    for item in extensions:
        interrupted.extend(
            await item.extension.interrupt_project(session, user.id, identifier)
        )
    runner: Runner = request.app.state.runner

    def stop_tasks(_: Session) -> None:
        runner.interrupt(interrupted)

    # A rolled-back deletion must leave the running tasks alone.
    event.listen(session.sync_session, "after_commit", stop_tasks, once=True)


@router.post("/{identifier}/restore")
async def restore_project(
    identifier: UUID, user: CurrentUser, session: WriteSession
) -> ProjectOutput:
    row = await project_repository(session, user.id, deleted=True).update(
        identifier, deleted_at=None, updated_at=utc_now()
    )
    return ProjectOutput.model_validate(row)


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
    session: WriteSession,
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


class DeletedProjectRuleOutput(ProjectRuleOutput):
    deleted_at: datetime


async def write_project_rules(
    project_id: UUID, user: CurrentUser, session: WriteSession
) -> ProjectChildRepository[ProjectRule]:
    return await project_children(
        session,
        user.id,
        project_id,
        ProjectRule,
        ProjectRule.deleted_at.is_(None),
        for_update=True,
    )


WriteProjectRules = Annotated[
    ProjectChildRepository[ProjectRule], Depends(write_project_rules)
]


@router.get("/{project_id}/rules")
async def list_project_rules(
    project_id: UUID,
    user: CurrentUser,
    session: SessionDependency,
    offset: Offset = 0,
    limit: Limit = 50,
    deleted: bool = False,
) -> list[DeletedProjectRuleOutput | ProjectRuleOutput]:
    output = DeletedProjectRuleOutput if deleted else ProjectRuleOutput
    order = (ProjectRule.deleted_at.desc(), ProjectRule.id.desc()) if deleted else ()
    visible = (
        ProjectRule.deleted_at.is_not(None)
        if deleted
        else ProjectRule.deleted_at.is_(None)
    )
    rules = await project_children(session, user.id, project_id, ProjectRule, visible)
    return [
        output.model_validate(row)
        for row in await rules.list(
            offset=offset, limit=limit, newest_first=True, order_by=order
        )
    ]


@router.post("/{project_id}/rules", status_code=201)
async def create_project_rule(
    data: ProjectRuleCreate, rules: WriteProjectRules
) -> ProjectRuleOutput:
    return ProjectRuleOutput.model_validate(await rules.create(**data.model_dump()))


@router.patch("/{project_id}/rules/{rule_id}")
async def update_project_rule(
    rule_id: UUID, data: ProjectRulePatch, rules: WriteProjectRules
) -> ProjectRuleOutput:
    row = await rules.update(rule_id, **data.model_dump(exclude_unset=True))
    return ProjectRuleOutput.model_validate(row)


@router.delete("/{project_id}/rules/{rule_id}", status_code=204)
async def delete_project_rule(rule_id: UUID, rules: WriteProjectRules) -> None:
    await rules.soft_delete(rule_id, deleted_at=utc_now())


@router.post("/{project_id}/rules/{rule_id}/restore")
async def restore_project_rule(
    project_id: UUID, rule_id: UUID, user: CurrentUser, session: WriteSession
) -> ProjectRuleOutput:
    trash = await project_children(
        session,
        user.id,
        project_id,
        ProjectRule,
        ProjectRule.deleted_at.is_not(None),
        for_update=True,
    )
    return ProjectRuleOutput.model_validate(
        await trash.update(rule_id, deleted_at=None)
    )
