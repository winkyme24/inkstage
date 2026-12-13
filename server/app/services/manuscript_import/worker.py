import asyncio
import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, RootModel, ValidationError

from app.core.errors import AppError
from app.core.i18n import load_messages, translate
from app.core.user_text import STORED_TEXT
from app.services.manuscript_import.data import ManuscriptEntryKind, Prepared
from app.services.manuscript_import.prepare import prepare

logger = logging.getLogger(__name__)


class ReaderInput(BaseModel):
    content_type: str
    key: str
    owner: UUID
    project: UUID
    locale: str
    confirming: bool


@dataclass
class ReaderError:
    code: str
    status: int
    params: dict[str, object]
    message_suffixes: tuple[str, ...]


class ReaderReply(RootModel[Prepared | ReaderError]):
    pass


SERVER_ROOT = Path(__file__).resolve().parents[3]
COMMAND = (sys.executable, "-B", "-m", "app.services.manuscript_import.worker")


def prepare_input(fields: ReaderInput, data: bytearray) -> Prepared:
    messages = load_messages()

    def title(kind: ManuscriptEntryKind, number: int) -> str:
        return translate(
            messages, f"import.title_{kind}", fields.locale, {"number": number}
        )

    return prepare(
        data,
        fields.content_type,
        bytes.fromhex(fields.key),
        fields.owner,
        fields.project,
        fallback_title=title,
        confirming=fields.confirming,
    )


def warn_difference(prepared: Prepared) -> None:
    preview = prepared.preview
    report = preview.report
    if (
        report.figures.difference
        or report.entries_with_difference
        or report.difference_outside_entries
    ):
        logger.warning(
            "Manuscript reader difference kind=%s difference=%d entries=%d",
            preview.kind,
            report.figures.difference,
            len(report.entries_with_difference),
        )


async def _exchange(data: bytes) -> bytes:
    # Shield startup as well as the exchange so a deadline can always reap the
    # subprocess, including when it expires while the process is starting.
    spawn = asyncio.create_task(
        asyncio.create_subprocess_exec(
            *COMMAND,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=SERVER_ROOT,
            env={key: os.environ[key] for key in ("SYSTEMROOT",) if key in os.environ},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    )
    exchange: asyncio.Task[tuple[bytes, bytes]] | None = None
    try:
        process = await asyncio.shield(spawn)
        exchange = asyncio.create_task(process.communicate(data))
        stdout, _ = await asyncio.shield(exchange)
    except asyncio.CancelledError:
        process = await spawn
        try:
            process.kill()
        except ProcessLookupError:
            pass
        if exchange is None:
            await process.communicate()
        else:
            await exchange
        raise
    if process.returncode != 0:
        raise AppError("internal_error", 500)
    return stdout


async def run_reader(fields: ReaderInput, data: bytearray) -> Prepared:
    try:
        result = ReaderReply.model_validate_json(
            await _exchange(fields.model_dump_json().encode("utf-8") + b"\n" + data),
            context=STORED_TEXT,
        ).root
    except (OSError, ValidationError):
        raise AppError("internal_error", 500) from None
    if isinstance(result, ReaderError):
        raise AppError(
            result.code,
            result.status,
            result.params,
            message_suffixes=result.message_suffixes,
        )
    warn_difference(result)
    return result


def main() -> None:
    fields = ReaderInput.model_validate_json(sys.stdin.buffer.readline())
    data = bytearray(sys.stdin.buffer.read())
    result: Prepared | ReaderError
    try:
        result = prepare_input(fields, data)
    except AppError as error:
        result = ReaderError(
            error.code, error.status, error.params, error.message_suffixes
        )
    sys.stdout.buffer.write(ReaderReply(result).model_dump_json().encode("utf-8"))


if __name__ == "__main__":
    main()
