from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field
from starlette._utils import get_route_path
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import QueryParams

from app.core.auth import CurrentUser
from app.core.download_tickets import DownloadTickets
from app.core.errors import AppError
from app.db.session import SessionDependency, begin_read_snapshot, write_session
from app.services.bundle_data import (
    BUNDLE_LIST_LIMITS,
    MAX_BUNDLE_BYTES,
    MAX_SCENE_VERSIONS,
    ExportScope,
    ImportResult,
)
from app.services.bundle_export import export_project
from app.services.bundle_import import import_project, parse_bundle
from app.services.bundle_markdown import markdown, scene_markdown
from app.services.entity_data import invalid_field
from app.services.project_data import Name
from app.services.projects import project_repository
from app.services.scene_assembly import assemble_scenes
from app.services.scenes import SceneStore

router = APIRouter(prefix="/api/projects")
type ExportFormat = Literal["markdown", "bundle"]


class DownloadTicketInput(BaseModel):
    # Leave room for a full selection of 5,000 repeated UUID query parameters.
    query: str = Field(max_length=256 * 1024)


class DownloadTicketOutput(BaseModel):
    ticket: str


@router.post("/{project_id}/export/ticket", status_code=201)
async def issue_download_ticket(
    project_id: UUID,
    data: DownloadTicketInput,
    request: Request,
    response: Response,
    user: CurrentUser,
    session: SessionDependency,
) -> DownloadTicketOutput:
    session_id: UUID | None = getattr(request.state, "login_session_id", None)
    if session_id is None:
        raise AppError("auth.authentication_required", 401)
    await project_repository(session, user.id).get(project_id)
    query = QueryParams(data.query)
    if "ticket" in query:
        raise AppError("auth.download_ticket_invalid", 403)
    tickets: DownloadTickets = request.app.state.download_tickets
    response.headers["Cache-Control"] = "no-store"
    return DownloadTicketOutput(
        ticket=tickets.issue(
            session_id,
            get_route_path(request.scope).removesuffix("/ticket"),
            query.multi_items(),
        )
    )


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
    scene_id: Annotated[
        list[UUID] | None, Query(max_length=BUNDLE_LIST_LIMITS["scenes"])
    ] = None,
    history: bool = False,
    omit_unchosen_generated: bool = False,
) -> Response:
    await begin_read_snapshot(session)
    await project_repository(session, user.id).get(project_id)
    tickets: DownloadTickets = request.app.state.download_tickets
    tickets.consume(request)
    messages = request.app.state.messages
    export = None
    if scope == "scenes":
        if format != "markdown":
            raise invalid_field("query.scope", "export_scope")
        if not scene_id:
            raise invalid_field("query.scene_id", "missing")
        if node_id is not None or entity_id:
            raise invalid_field("query.scope", "export_scope")
    else:
        if scene_id is not None:
            raise invalid_field("query.scene_id", "export_scope")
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
    assembly = None
    if format == "markdown" and scope in {"project", "scenes"}:
        project = await project_repository(session, user.id).get(project_id)
        assembly = await assemble_scenes(
            SceneStore(session, project),
            selected=set(scene_id) if scene_id is not None else None,
            include_text=True,
        )
    await session.commit()
    if format == "markdown":
        content = (
            await run_in_threadpool(markdown, export, messages, user.locale)
            if export is not None
            else ""
        )
        if assembly is not None:
            scenes = await run_in_threadpool(
                scene_markdown, assembly, messages, user.locale
            )
            if scenes:
                content = f"{content}\n{scenes}" if content else scenes
        media_type, extension = "text/markdown", "md"
    else:
        assert export is not None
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
        assert export is not None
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
    async with write_session(request) as writer:
        return await import_project(writer, user.id, bundle, name=name)
