from asyncio import (
    FIRST_COMPLETED,
    Semaphore,
    create_task,
    gather,
    get_running_loop,
    timeout,
    timeout_at,
    wait,
)
from uuid import NAMESPACE_OID, UUID, uuid5

from fastapi import APIRouter, Request
from starlette.requests import ClientDisconnect

from app.core.auth import CurrentUser
from app.core.errors import AppError
from app.core.i18n import translate
from app.db.session import SessionDependency
from app.services.manuscript_import.book_preview import fill_book_headings
from app.services.manuscript_import.data import (
    ImportedManuscript,
    ManuscriptImportSummary,
    ManuscriptPreview,
    Prepared,
    RemovedManuscript,
)
from app.services.manuscript_import.reader_data import ManuscriptEntryKind
from app.services.manuscript_import.store import (
    confirm_manuscript,
    list_manuscripts,
    next_manuscript_id,
    remove_manuscript,
)
from app.services.manuscript_import.upload import MAX_REQUEST
from app.services.manuscript_import.worker import run_reader
from app.services.projects import project_repository, project_writer
from app.services.scenes import SceneStore

READER_TIMEOUT = 60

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


async def _wait_for_disconnect(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _prepare(
    request: Request,
    project_id: UUID,
    user: CurrentUser,
    *,
    confirming: bool = False,
) -> Prepared:
    uploads: Semaphore = request.app.state.manuscript_uploads
    slots: Semaphore = request.app.state.manuscript_slots
    clock = get_running_loop()
    deadline = clock.time() + READER_TIMEOUT

    def fallback_title(kind: ManuscriptEntryKind, number: int) -> str:
        return translate(
            request.app.state.messages,
            f"import.title_{kind}",
            user.locale,
            {"number": number},
        )

    async def read(data: bytearray) -> Prepared:
        async with slots:
            return await run_reader(
                request.app.state.reader_processes,
                data,
                request.headers.get("content-type", ""),
                request.app.state.manuscript_key,
                user.id,
                project_id,
                fallback_title=fallback_title,
                confirming=confirming,
            )

    try:
        async with timeout_at(deadline), uploads:
            data = await _body(request)
            reader = create_task(read(data))
            disconnect = create_task(_wait_for_disconnect(request))
            try:
                done, _ = await wait((reader, disconnect), return_when=FIRST_COMPLETED)
                if disconnect in done:
                    disconnect.result()
                    raise ClientDisconnect
                if clock.time() >= deadline:
                    raise TimeoutError
                return reader.result()
            finally:
                disconnect.cancel()
                reader.cancel()
                await gather(disconnect, reader, return_exceptions=True)
    except ClientDisconnect:
        raise AppError("import.upload_cancelled", 499) from None
    except TimeoutError:
        raise AppError(
            "import.reader_timeout", 408, {"seconds": READER_TIMEOUT}
        ) from None


@router.post("/preview", openapi_extra=request_schema())
async def preview(
    request: Request,
    project_id: UUID,
    user: CurrentUser,
    session: SessionDependency,
) -> ManuscriptPreview:
    await project_repository(session, user.id).get(project_id)
    await session.commit()
    prepared = await _prepare(request, project_id, user)
    project = await project_repository(session, user.id).get(project_id)
    store = SceneStore(session, project)
    if (anchor := prepared.preview.choices.after_scene_id) is not None:
        await store.manuscript_anchor(anchor)
    prepared.preview.import_id = await next_manuscript_id(
        store, prepared.preview.import_id
    )
    await fill_book_headings(store, prepared)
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
    prepared = await _prepare(request, project_id, user, confirming=True)
    token = prepared.submitted_token
    if token is None or len(token) != 64:
        raise AppError("import.preview_changed", 409)
    async with project_writer(
        request.app.state.write_session_factory, user.id, project_id
    ) as (writer, project):
        return await confirm_manuscript(
            SceneStore(writer, project),
            uuid5(NAMESPACE_OID, token),
            prepared,
        )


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
