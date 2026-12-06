import asyncio
import hashlib
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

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
class Failures:
    first: float
    count: int = 0
    blocked_until: float = 0


class LoginThrottle:
    window = 15 * 60

    def __init__(self, maximum: int) -> None:
        self.maximum = maximum
        self.clock: Callable[[], float] = time.monotonic
        self.failures: dict[str, Failures] = {}
        # Serializing attempts prevents concurrent password checks bypassing the cap.
        self.lock = asyncio.Lock()

    def check(self, email: str) -> None:
        now = self.clock()
        self.failures = {
            key: value
            for key, value in self.failures.items()
            if now < max(value.first + self.window, value.blocked_until)
        }
        state = self.failures.get(email)
        if state is not None and now < state.blocked_until:
            raise AppError("auth.invalid_credentials", 401)

    def fail(self, email: str) -> None:
        now = self.clock()
        state = self.failures.setdefault(email, Failures(first=now))
        state.count += 1
        if state.count >= self.maximum:
            state.blocked_until = now + self.window

    def clear(self, email: str) -> None:
        self.failures.pop(email, None)
