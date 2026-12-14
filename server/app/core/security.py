import asyncio
import hashlib
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from math import ceil

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import Settings
from app.core.errors import AppError


class Passwords:
    def __init__(self, settings: Settings) -> None:
        self.hasher = PasswordHasher(
            time_cost=settings.argon2_time_cost,
            memory_cost=settings.argon2_memory_cost,
            parallelism=settings.argon2_parallelism,
        )
        self.dummy_hash = ""

    async def initialize(self) -> None:
        self.dummy_hash = await self.hash(secrets.token_urlsafe(32))

    async def hash(self, password: str) -> str:
        if len(password) < 10:
            raise AppError("auth.password_too_short", 422)
        return await asyncio.to_thread(self.hasher.hash, password)

    async def verify(self, hashed: str, password: str) -> bool:
        try:
            return await asyncio.to_thread(self.hasher.verify, hashed, password)
        except (VerificationError, InvalidHashError):
            return False


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass
class AttemptWindow:
    expires_at: float
    count: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class LoginThrottle:
    window = 15 * 60

    def __init__(self, maximum: int) -> None:
        self.maximum = maximum
        self.clock: Callable[[], float] = time.monotonic
        self.attempts: dict[str, AttemptWindow] = {}
        self.next_cleanup = 0.0

    async def reserve(self, email: str) -> AttemptWindow | None:
        now = self.clock()
        if now >= self.next_cleanup:
            self.attempts = {
                key: state
                for key, state in self.attempts.items()
                if now < state.expires_at
            }
            self.next_cleanup = now + self.window
        state = self.attempts.get(email)
        if state is None or now >= state.expires_at:
            state = self.attempts[email] = AttemptWindow(expires_at=now + self.window)

        async with state.lock:
            if state.count >= self.maximum:
                return None
            state.count += 1
            if state.count == self.maximum:
                state.expires_at = now + self.window
        return state

    async def clear(self, email: str, reservation: AttemptWindow) -> None:
        async with reservation.lock:
            # A slow success must not clear a newer window for this email.
            if self.attempts.get(email) is reservation:
                del self.attempts[email]

    async def release(self, key: str, reservation: AttemptWindow) -> None:
        async with reservation.lock:
            reservation.count -= 1
            if not reservation.count and self.attempts.get(key) is reservation:
                del self.attempts[key]

    def retry_after(self, key: str) -> int:
        return max(1, ceil(self.attempts[key].expires_at - self.clock()))
