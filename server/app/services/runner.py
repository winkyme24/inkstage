import asyncio
import logging
from collections.abc import Coroutine, Iterable, Iterator
from contextlib import contextmanager
from typing import Any, Literal
from uuid import UUID

logger = logging.getLogger(__name__)


class Runner:
    def __init__(self) -> None:
        self._stops: dict[UUID, Literal["cancelled", "interrupted"]] = {}
        self._tasks: dict[UUID, asyncio.Task[None]] = {}
        self._saving: set[UUID] = set()
        self._progress: dict[UUID, tuple[int, int, str]] = {}

    def spawn(self, run_id: UUID, coroutine: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(coroutine)
        self._tasks[run_id] = task
        task.add_done_callback(lambda done: self._finished(run_id, done))

    def _finished(self, run_id: UUID, task: asyncio.Task[None]) -> None:
        self._tasks.pop(run_id, None)
        self._stops.pop(run_id, None)
        self._progress.pop(run_id, None)
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.error(
                "Background run %s stopped with %s", run_id, type(error).__name__
            )

    def stop_status(self, run_id: UUID) -> Literal["cancelled", "interrupted"]:
        return self._stops.get(run_id, "interrupted")

    def is_stopping(self, run_id: UUID) -> bool:
        return run_id in self._stops

    def progress(self, run_id: UUID) -> tuple[int, int, str] | None:
        return self._progress.get(run_id)

    def write_progress(
        self, run_id: UUID, position: int, total: int, text: str
    ) -> None:
        self._progress[run_id] = (position, total, text)

    def clear_progress(self, run_id: UUID) -> None:
        self._progress.pop(run_id, None)

    @contextmanager
    def saving(self, run_id: UUID) -> Iterator[None]:
        # A stop during a short commit takes effect before the next call.
        self._saving.add(run_id)
        try:
            yield
        finally:
            self._saving.discard(run_id)

    def interrupt(self, run_ids: Iterable[UUID]) -> None:
        for run_id in run_ids:
            self._request_stop(run_id, "interrupted")

    async def cancel(self, run_id: UUID) -> None:
        await self._stop([run_id], "cancelled")

    async def shutdown(self) -> None:
        await self._stop(list(self._tasks), "interrupted")

    async def _stop(
        self, run_ids: list[UUID], status: Literal["cancelled", "interrupted"]
    ) -> None:
        tasks = [
            task
            for run_id in run_ids
            if (task := self._request_stop(run_id, status)) is not None
        ]
        if tasks:
            await asyncio.shield(asyncio.gather(*tasks, return_exceptions=True))

    def _request_stop(
        self, run_id: UUID, status: Literal["cancelled", "interrupted"]
    ) -> asyncio.Task[None] | None:
        task = self._tasks.get(run_id)
        if task is not None and not task.cancelling():
            self._stops.setdefault(run_id, status)
            if run_id not in self._saving:
                task.cancel()
        return task
