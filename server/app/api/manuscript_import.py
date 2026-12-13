from asyncio import Semaphore, timeout
from uuid import NAMESPACE_OID, UUID, uuid5

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from app.core.auth import CurrentUser
from app.core.errors import AppError
from app.core.i18n import translate
from app.db.session import SessionDependency
from app.services.manuscript_import.data import (
    ImportedManuscript,
    ManuscriptEntryKind,
    ManuscriptImportSummary,
    ManuscriptPreview,
    Prepared,
    RemovedManuscript,
)
from app.services.manuscript_import.prepare import check_acceptance, prepare
from app.services.manuscript_import.store import (
    confirm_manuscript,
    list_manuscripts,
    remove_manuscript,
    replay_manuscript,
)
from app.services.manuscript_import.upload import MAX_REQUEST, Upload
from app.services.projects import project_repository, project_writer
from app.services.scenes import SceneStore

router = APIRouter(prefix="/api/projects/{project_id}/manuscript-import")


def request_schema(*, confirm: bool = False) -> dict[str, object]:
    properties: dict[str, object] = {
        "file": {"type": "string", "format": "binary"},
        "encoding": {"$ref": "#/components/schemas/ManuscriptEncoding"},
        "choices": {
            "type": "string",
            "contentMediaType": "application/json",
            "contentSchema": {"$ref": "#/components/schemas/ImportChoices"},
        },
    }
    if confirm:
        properties |= {
            "token": {"type": "string"},
            "accepted_difference": {"type": "integer"},
        }
    return {
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file", "token"] if confirm else ["file"],
                        "properties": properties,
                    },
                },
            },
        },
    }


async def _body(request: Request) -> bytearray:
    limit = str(MAX_REQUEST)
    content_length = request.headers.get("content-length", "")
    if content_length.isascii() and content_length.isdecimal():
        digits = content_length.lstrip("0")
        if (len(digits), digits) > (len(limit), limit):
            raise AppError("import.manuscript_too_large", 413)
    data = bytearray()
    try:
        async with timeout(30):
            async for chunk in request.stream():
                if len(data) + len(chunk) > MAX_REQUEST:
                    raise AppError("import.manuscript_too_large", 413)
                data.extend(chunk)
    except TimeoutError:
        raise AppError("import.upload_timeout", 408) from None
    return data


async def _prepare(
    request: Request,
    project_id: UUID,
    user: CurrentUser,
    *,
    confirming: bool = False,
) -> tuple[Prepared, Upload]:
    uploads: Semaphore = request.app.state.manuscript_uploads
    async with uploads:
        return await _prepare_upload(request, project_id, user, confirming=confirming)


async def _prepare_upload(
    request: Request,
    project_id: UUID,
    user: CurrentUser,
    *,
    confirming: bool,
) -> tuple[Prepared, Upload]:
    data = await _body(request)
    key: bytes = request.app.state.manuscript_key

    def title(kind: ManuscriptEntryKind, number: int) -> str:
        return translate(
            request.app.state.messages,
            f"import.title_{kind}",
            user.locale,
            {"number": number},
        )

    slots: Semaphore = request.app.state.manuscript_slots
    async with slots:
        return await run_in_threadpool(
            prepare,
            data,
            request.headers.get("content-type", ""),
            key,
            user.id,
            project_id,
            fallback_title=title,
            confirming=confirming,
        )


@router.post("/preview", openapi_extra=request_schema())
async def preview(
    request: Request,
    project_id: UUID,
    user: CurrentUser,
    session: SessionDependency,
) -> ManuscriptPreview:
    await project_repository(session, user.id).get(project_id)
    await session.commit()
    prepared, _ = await _prepare(request, project_id, user)
    if (anchor := prepared.preview.choices.after_scene_id) is not None:
        project = await project_repository(session, user.id).get(project_id)
        await SceneStore(session, project).manuscript_anchor(anchor)
    return prepared.preview


@router.post("", status_code=201, openapi_extra=request_schema(confirm=True))
async def confirm(
    request: Request,
    project_id: UUID,
    user: CurrentUser,
    session: SessionDependency,
) -> ImportedManuscript:
    await project_repository(session, user.id).get(project_id)
    await session.commit()
    prepared, upload = await _prepare(request, project_id, user, confirming=True)
    if not prepared.matching_token:
        # Only an already committed receipt can authorize a replay after restart.
        if upload.token is None or len(upload.token) != 64:
            raise AppError("import.preview_changed", 409)
        project = await project_repository(session, user.id).get(project_id)
        result = await replay_manuscript(
            SceneStore(session, project), uuid5(NAMESPACE_OID, upload.token), prepared
        )
        check_acceptance(prepared.preview.report, upload)
        return result
    async with project_writer(
        request.app.state.write_session_factory, user.id, project_id
    ) as (writer, project):
        return await confirm_manuscript(SceneStore(writer, project), prepared)


@router.get("")
async def list_imports(
    project_id: UUID,
    user: CurrentUser,
    session: SessionDependency,
) -> list[ManuscriptImportSummary]:
    project = await project_repository(session, user.id).get(project_id)
    return await list_manuscripts(SceneStore(session, project))


@router.delete("/{import_id}")
async def remove(
    request: Request,
    project_id: UUID,
    import_id: UUID,
    user: CurrentUser,
    session: SessionDependency,
) -> RemovedManuscript:
    await session.commit()
    async with project_writer(
        request.app.state.write_session_factory, user.id, project_id
    ) as (writer, project):
        return await remove_manuscript(SceneStore(writer, project), import_id)
