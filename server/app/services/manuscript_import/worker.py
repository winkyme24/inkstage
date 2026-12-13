import asyncio
import logging
import os
import subprocess
import sys
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.core.app_error import AppError
from app.services.manuscript_import.data import Prepared
from app.services.manuscript_import.prepare import prepare
from app.services.manuscript_import.reader import manuscript_kind, read_plan
from app.services.manuscript_import.reader_data import (
    ManuscriptEntryKind,
    ManuscriptKind,
    ReaderPlan,
)
from app.services.manuscript_import.upload import Upload, parse_upload
from app.services.manuscript_import.word_process import (
    FRAME,
    MAX_OPTIONS,
    MAX_REPLY,
    WordError,
    WordOptions,
    WordReply,
)

logger = logging.getLogger(__name__)
SERVER_ROOT = Path(__file__).resolve().parents[3]
COMMAND = (sys.executable, "-B", "-m", "app.services.manuscript_import.word_process")
IDLE_SECONDS = 60


async def _exchange(
    process: asyncio.subprocess.Process, data: bytes, options: WordOptions
) -> bytes:
    assert process.stdin is not None and process.stdout is not None
    metadata = options.model_dump_json(exclude_defaults=True).encode()
    if len(metadata) > MAX_OPTIONS:
        raise AppError("import.manuscript_too_large", 413)
    process.stdin.write(FRAME.pack(len(metadata)))
    process.stdin.write(metadata)
    process.stdin.write(FRAME.pack(len(data)))
    process.stdin.write(data)
    await process.stdin.drain()
    (size,) = FRAME.unpack(await process.stdout.readexactly(FRAME.size))
    if not 0 < size <= MAX_REPLY:
        raise AppError("import.word_limits", 422)
    return await process.stdout.readexactly(size)


class WordProcesses:
    def __init__(self) -> None:
        self._idle: tuple[asyncio.subprocess.Process, asyncio.TimerHandle] | None = None
        self._running: dict[asyncio.subprocess.Process, asyncio.Task[bytes] | None] = {}
        self._reaping: dict[asyncio.subprocess.Process, asyncio.Task[None]] = {}
        self._spawning: set[asyncio.Task[asyncio.subprocess.Process]] = set()
        self._closed = False

    async def _start(self) -> asyncio.subprocess.Process:
        async def start() -> asyncio.subprocess.Process:
            process = await asyncio.create_subprocess_exec(
                *COMMAND,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=SERVER_ROOT,
                env={
                    key: os.environ[key] for key in ("SYSTEMROOT",) if key in os.environ
                },
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self._running[process] = None
            return process

        spawn = asyncio.create_task(start())
        self._spawning.add(spawn)
        spawn.add_done_callback(self._spawning.discard)
        try:
            process = await asyncio.shield(spawn)
        except asyncio.CancelledError:
            process = await spawn
            await self._discard(process)
            raise
        if self._closed:
            await self._discard(process)
            raise AppError("internal_error", 500)
        return process

    def _take_idle(self) -> asyncio.subprocess.Process | None:
        if self._idle is None:
            return None
        process, timer = self._idle
        self._idle = None
        timer.cancel()
        return process

    def _expire_idle(self) -> None:
        if (process := self._take_idle()) is not None:
            self._retire(process)

    def _retire(self, process: asyncio.subprocess.Process) -> asyncio.Task[None] | None:
        if process not in self._running:
            return self._reaping.get(process)

        exchange = self._running.pop(process)
        with suppress(ProcessLookupError):
            process.kill()

        async def reap() -> None:
            if exchange is not None:
                with suppress(OSError, EOFError, AppError):
                    await exchange
            # Drain any unread output after a protocol error before waiting for exit.
            with suppress(OSError):
                await process.communicate()
            await process.wait()

        task = asyncio.create_task(reap())
        self._reaping[process] = task
        task.add_done_callback(lambda _: self._reaping.pop(process))
        return task

    async def _discard(self, process: asyncio.subprocess.Process) -> None:
        if (task := self._retire(process)) is not None:
            await asyncio.shield(task)

    async def close(self) -> None:
        self._closed = True
        self._expire_idle()
        await asyncio.gather(*self._spawning, return_exceptions=True)
        for process in tuple(self._running):
            self._retire(process)
        await asyncio.gather(*self._reaping.values())

    async def read(self, data: bytes, options: WordOptions) -> ReaderPlan:
        if self._closed:
            raise AppError("internal_error", 500)
        process = self._take_idle()
        if process is not None and process.returncode is not None:
            await self._discard(process)
            process = None
        try:
            if process is None:
                process = await self._start()
            exchange = asyncio.create_task(_exchange(process, data, options))
            self._running[process] = exchange
            result = WordReply.model_validate_json(await asyncio.shield(exchange)).root
            if isinstance(result, WordError):
                raise AppError(
                    result.code,
                    result.status,
                    result.params,
                    message_suffixes=result.message_suffixes,
                )
        except (OSError, EOFError, ValidationError):
            if process is not None:
                await self._discard(process)
            raise AppError("internal_error", 500) from None
        except (asyncio.CancelledError, AppError):
            if process is not None:
                await self._discard(process)
            raise
        if not self._closed and self._idle is None:
            self._running[process] = None
            timer = asyncio.get_running_loop().call_later(
                IDLE_SECONDS, self._expire_idle
            )
            self._idle = process, timer
        else:
            await self._discard(process)
        return result


def _load_upload(data: bytearray, content_type: str) -> tuple[Upload, ManuscriptKind]:
    upload = parse_upload(data, content_type)
    return upload, manuscript_kind(upload.file, upload.filename)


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


async def run_reader(
    word: WordProcesses,
    data: bytearray,
    content_type: str,
    key: bytes,
    owner: UUID,
    project: UUID,
    *,
    fallback_title: Callable[[ManuscriptEntryKind, int], str],
    confirming: bool,
) -> Prepared:
    upload, kind = await run_in_threadpool(_load_upload, data, content_type)
    decoded = (
        await word.read(
            upload.file, WordOptions(choices=upload.choices, confirming=confirming)
        )
        if kind == "word"
        else None
    )

    def finish() -> Prepared:
        # Classification routes every possible ZIP or Word input to the worker.
        manuscript = (
            decoded
            if decoded is not None
            else read_plan(
                upload.file,
                upload.filename,
                upload.encoding,
                upload.choices,
                confirming=confirming,
            )
        )
        return prepare(
            upload,
            manuscript,
            key,
            owner,
            project,
            fallback_title=fallback_title,
            confirming=confirming,
        )

    local = asyncio.create_task(run_in_threadpool(finish))
    try:
        prepared = await asyncio.shield(local)
    except asyncio.CancelledError:
        # Keep the request's processing slot until the bounded local work ends.
        with suppress(Exception):
            await local
        raise
    warn_difference(prepared)
    return prepared
