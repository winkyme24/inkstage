"""Timeouts for test synchronization that discount late event-loop heartbeats."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from dataclasses import dataclass


@dataclass
class _WaitBudget:
    sleep_lag: float = 0.0

    async def expire(self, cancellation: asyncio.Timeout, seconds: float) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        while (remaining := deadline - loop.time()) > 0:
            started = loop.time()
            interval = min(remaining, 0.1)
            await asyncio.sleep(interval)
            lag = max(0.0, loop.time() - started - interval)
            self.sleep_lag += lag
            deadline += lag
        # Only arm cancellation after a heartbeat can account for any loop pause.
        cancellation.reschedule(loop.time())


@asynccontextmanager
async def active_timeout(seconds: float) -> AsyncIterator[None]:
    budget = _WaitBudget()
    try:
        async with asyncio.timeout(None) as timeout:
            timer = asyncio.create_task(budget.expire(timeout, seconds))
            try:
                yield
            finally:
                timer.cancel()
                await asyncio.gather(timer, return_exceptions=True)
    except TimeoutError as exc:
        exc.add_note(f"Excluded event loop sleep lag: {budget.sleep_lag:.3f}s")
        raise
    finally:
        if budget.sleep_lag >= 0.1:
            logging.getLogger(__name__).warning(
                "Wait excluded %.3fs of event loop sleep lag", budget.sleep_lag
            )


async def wait_with_active_timeout[T](awaitable: Awaitable[T], seconds: float) -> T:
    async with active_timeout(seconds):
        return await awaitable
