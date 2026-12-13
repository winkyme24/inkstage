import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import Field, StrictInt
from starlette.concurrency import run_in_threadpool

from app.core.auth import CurrentUser
from app.core.i18n import translate
from app.db.session import SessionDependency, WriteSession, begin_read_snapshot
from app.outputs.contracts import (
    DOCX_MEDIA_TYPE,
    EPUB_MEDIA_TYPE,
    ExportOptions,
    FileFormat,
    OutputContext,
    OutputInfo,
    OutputReport,
    OutputScenes,
)
from app.outputs.registry import file_output, output_modules
from app.services.entity_data import StrictFields, invalid_field
from app.services.output_data import (
    LayoutChange,
    LayoutMark,
    LayoutSettings,
    OutputForm,
)
from app.services.output_layouts import Layout, OutputLayouts
from app.services.projects import project_repository
from app.services.scene_assembly import assemble_scenes
from app.services.scenes import SceneStore

router = APIRouter(prefix="/api")
_project_outputs = "/projects/{project_id}/outputs/{form}"
FormPath = Annotated[OutputForm, Path()]


class LayoutRequest(StrictFields):
    settings: LayoutSettings
    marks: list[LayoutMark]
    revision: Annotated[StrictInt, Field(ge=0, le=2**31 - 1)]


class LayoutResponse(LayoutRequest):
    layout_changes: list[LayoutChange]


def layout_response(layout: Layout, changes: list[LayoutChange]) -> LayoutResponse:
    return LayoutResponse(
        settings=layout.settings,
        marks=layout.marks,
        revision=layout.revision,
        layout_changes=changes,
    )


@router.get("/outputs")
async def list_outputs(user: CurrentUser) -> list[OutputInfo]:
    return output_modules()


@router.get(_project_outputs + "/layout")
async def read_layout(
    project_id: UUID, form: FormPath, user: CurrentUser, session: SessionDependency
) -> LayoutResponse:
    await begin_read_snapshot(session)
    project = await project_repository(session, user.id).get(project_id)
    return layout_response(await OutputLayouts(session, project).get(form), [])


@router.put(_project_outputs + "/layout")
async def save_layout(
    project_id: UUID,
    form: FormPath,
    data: LayoutRequest,
    user: CurrentUser,
    session: WriteSession,
) -> LayoutResponse:
    project = await project_repository(session, user.id).get(
        project_id, for_update=True
    )
    layout, changes = await OutputLayouts(session, project).save(
        form, data.settings, data.marks, data.revision
    )
    return layout_response(layout, changes)


async def read_context(
    project_id: UUID,
    form: OutputForm,
    inputs: tuple[str, ...],
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> OutputContext:
    await begin_read_snapshot(session)
    project = await project_repository(session, user.id).get(project_id)
    layout = (
        await OutputLayouts(session, project).get(form)
        if "layout" in inputs or "scenes" in inputs
        else None
    )
    assembly = None
    if "scenes" in inputs and layout is not None:
        selected = await assemble_scenes(
            SceneStore(session, project),
            include_text=True,
            format="prose" if form == "novel" else "screenplay",
            excluded=frozenset(mark.scene_id for mark in layout.marks if mark.left_out),
        )
        assembly = OutputScenes(
            tuple(selected.scenes), selected.report, tuple(selected.titles)
        )
    public_layout = layout if "layout" in inputs else None
    messages = request.app.state.messages
    language = (
        "zh-CN" if project.writing_language.lower().split("-")[0] == "zh" else "en"
    )
    context = OutputContext(
        user.id,
        project.id,
        project.name if public_layout else "",
        form,
        public_layout.settings if public_layout else None,
        tuple(public_layout.marks) if public_layout else (),
        assembly,
        translate(messages, "export.scene_unplaced", language, {}),
        translate(messages, "export.scene_placeholder", language, {}),
        translate(messages, "export.contents", language, {}),
        translate(messages, "export.untitled", language, {}),
    )
    await session.commit()
    return context


@router.get(_project_outputs + "/report")
async def output_report(
    project_id: UUID,
    form: FormPath,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> OutputReport:
    output = file_output(form)
    context = await read_context(
        project_id, form, output.info.inputs, request, user, session
    )
    return await run_in_threadpool(output.report, context)


@router.get(
    _project_outputs + "/export",
    response_class=Response,
    responses={
        200: {
            "content": {
                "text/plain": {"schema": {"type": "string", "format": "binary"}},
                "text/markdown": {"schema": {"type": "string", "format": "binary"}},
                "application/zip": {"schema": {"type": "string", "format": "binary"}},
                DOCX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}},
                EPUB_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}},
            },
            "headers": {
                "Inkstage-Output-Report": {
                    "schema": {"type": "string"},
                    "description": "JSON counts from the output report.",
                },
                "Content-Disposition": {"schema": {"type": "string"}},
            },
        },
    },
)
async def export_output(
    project_id: UUID,
    form: FormPath,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
    format: Annotated[FileFormat, Query()],
    first: Annotated[int | None, Query(alias="from", ge=1)] = None,
    last: Annotated[int | None, Query(alias="to", ge=1)] = None,
    split: bool = False,
) -> Response:
    output = file_output(form)
    if format not in output.info.formats:
        raise invalid_field("query.format", "export_format")
    context = await read_context(
        project_id, form, output.info.inputs, request, user, session
    )
    rendered = await run_in_threadpool(
        output.render, context, format, ExportOptions(first, last, split)
    )
    return Response(
        rendered.content,
        media_type=rendered.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{rendered.filename}"',
            "Cache-Control": "private, no-store",
            "Inkstage-Output-Report": json.dumps(
                rendered.report.counts(), separators=(",", ":")
            ),
        },
    )
