import asyncio
import logging
from collections.abc import Coroutine, Iterable
from typing import Any, Literal
from uuid import UUID

logger = logging.getLogger(__name__)


class Runner:
    def __init__(self) -> None:
        self._stops: dict[UUID, Literal["cancelled", "interrupted"]] = {}
        self._tasks: dict[UUID, asyncio.Task[None]] = {}

    def spawn(self, run_id: UUID, coroutine: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(coroutine)
        self._tasks[run_id] = task
        task.add_done_callback(lambda done: self._finished(run_id, done))

    def _finished(self, run_id: UUID, task: asyncio.Task[None]) -> None:
        self._tasks.pop(run_id, None)
        self._stops.pop(run_id, None)
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.error(
                "Background run %s stopped with %s", run_id, type(error).__name__
            )

    def stop_status(self, run_id: UUID) -> Literal["cancelled", "interrupted"]:
        return self._stops.get(run_id, "interrupted")

    def is_stopping(self, run_id: UUID) -> bool:
        return run_id in self._stops

    def interrupt_after_attempt(self, run_ids: Iterable[UUID]) -> None:
        for run_id in run_ids:
            if run_id in self._tasks:
                self._stops.setdefault(run_id, "interrupted")

    async def cancel(self, run_id: UUID) -> None:
        await self._stop([run_id], "cancelled")

    async def shutdown(self) -> None:
        await self._stop(list(self._tasks), "interrupted")

    async def _stop(
        self, run_ids: list[UUID], status: Literal["cancelled", "interrupted"]
    ) -> None:
        tasks = []
        for run_id in run_ids:
            if (task := self._tasks.get(run_id)) is None:
                continue
            if not task.cancelling():
                self._stops[run_id] = status
                task.cancel()
            tasks.append(task)
        if tasks:
            await asyncio.shield(asyncio.gather(*tasks, return_exceptions=True))
