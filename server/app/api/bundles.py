from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app.core.auth import CurrentUser
from app.core.errors import AppError
from app.db.session import SessionDependency
from app.services.bundle_data import (
    BUNDLE_LIST_LIMITS,
    MAX_BUNDLE_BYTES,
    MAX_SCENE_VERSIONS,
    ExportScope,
    ImportResult,
)
from app.services.bundle_export import export_project
from app.services.bundle_import import import_project, parse_bundle
from app.services.bundle_markdown import markdown
from app.services.project_data import Name

router = APIRouter(prefix="/api/projects")
type ExportFormat = Literal["markdown", "bundle"]


@router.get("/{project_id}/export")
async def download(
    project_id: UUID,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
    format: Annotated[ExportFormat, Query()],
    scope: Annotated[ExportScope, Query()] = "project",
    node_id: UUID | None = None,
    entity_id: Annotated[list[UUID] | None, Query()] = None,
    history: bool = False,
    omit_unchosen_generated: bool = False,
) -> Response:
    export = await export_project(
        session,
        user.id,
        project_id,
        scope=scope,
        node_id=node_id,
        entity_ids=entity_id or [],
        history=history and format == "bundle",
        omit_unchosen_generated=omit_unchosen_generated,
        include_scenes=format == "bundle",
    )
    await session.commit()
    if format == "markdown":
        content = await run_in_threadpool(
            markdown,
            export,
            request.app.state.messages,
            user.locale,
        )
        media_type, extension = "text/markdown", "md"
    else:
        skipped = {"settings"} if export.bundle.settings is None else set()
        if export.bundle.entity_revisions is None:
            skipped.add("entity_revisions")
        if export.bundle.writing is None:
            skipped.add("writing")
        content = await run_in_threadpool(
            export.bundle.model_dump_json, exclude=skipped
        )
        media_type, extension = "application/json", "json"
    filename = f"inkstage-{scope}.{extension}"
    response = Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )
    if format == "bundle":
        exceeds = ["bytes"] if len(response.body) > MAX_BUNDLE_BYTES else []
        exceeds.extend(
            field
            for field, limit in BUNDLE_LIST_LIMITS.items()
            if len(getattr(export.bundle, field) or []) > limit
        )
        if export.bundle.scene_version_count > MAX_SCENE_VERSIONS:
            exceeds.append("scene_versions")
        if exceeds:
            response.headers["Inkstage-Import-Exceeds"] = ",".join(exceeds)
    return response


@router.post(
    "/import",
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"type": "object"}}},
        }
    },
)
async def upload(
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
    name: Annotated[Name | None, Query()] = None,
) -> ImportResult:
    await session.commit()
    length = request.headers.get("content-length", "")
    if length.isascii() and length.isdecimal():
        # Compare text first so arbitrarily long numeric headers never reach int().
        digits = length.lstrip("0")
        maximum = str(MAX_BUNDLE_BYTES)
        if len(digits) > len(maximum) or (
            len(digits) == len(maximum) and digits > maximum
        ):
            raise AppError("import.too_large", 413)
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > MAX_BUNDLE_BYTES:
            raise AppError("import.too_large", 413)
        payload.extend(chunk)
    bundle = await run_in_threadpool(parse_bundle, payload)
    async with request.app.state.write_session_factory.begin() as writer:
        return await import_project(writer, user.id, bundle, name=name)
