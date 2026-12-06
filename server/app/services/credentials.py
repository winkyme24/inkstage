from uuid import UUID

from cryptography.fernet import InvalidToken, MultiFernet
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import AppError
from app.core.ownership import OwnedRepository, unscoped
from app.db.base import utc_now
from app.db.models.credentials import Credential


class CredentialRepository(OwnedRepository[Credential]):
    def __init__(self, session: AsyncSession, owner_id: UUID) -> None:
        super().__init__(session, Credential, owner_id, Credential.revoked_at.is_(None))

    async def check_label(self, label: str, current: UUID | None = None) -> None:
        filters: tuple[ColumnElement[bool], ...] = (Credential.label == label,)
        if current is not None:
            filters += (Credential.id != current,)
        if await self.list(limit=1, extra=filters):
            raise AppError("credentials.duplicate_label", 409)

    async def add(self, label: str, **values: object) -> Credential:
        await self.check_label(label)
        try:
            return await self.create(label=label, **values)
        except IntegrityError:
            raise AppError("credentials.duplicate_label", 409) from None

    async def change(self, identifier: UUID, **values: object) -> Credential:
        await self.get(identifier)
        label = values.get("label")
        if isinstance(label, str):
            await self.check_label(label, identifier)
        try:
            return await self.update(identifier, **values)
        except IntegrityError:
            raise AppError("credentials.duplicate_label", 409) from None

    async def revoke(self, identifier: UUID) -> None:
        await self.soft_delete(
            identifier, revoked_at=utc_now(), encrypted_key=None, key_last4=""
        )


async def reveal_for_call(
    repository: CredentialRepository,
    identifier: UUID,
    keyring: MultiFernet,
) -> str:
    credential = await repository.get(identifier)
    if credential.encrypted_key is None or credential.status != "active":
        raise AppError("not_found", 404)
    try:
        return keyring.decrypt(credential.encrypted_key).decode("utf-8")
    except (InvalidToken, UnicodeError):
        raise AppError("credentials.unreadable", 500) from None


async def rotate_master_keys(session: AsyncSession, keyring: MultiFernet) -> int:
    try:
        with unscoped("CLI rotation of encrypted credentials"):
            rows = await session.scalars(
                select(Credential).where(Credential.encrypted_key.is_not(None))
            )
        count = 0
        for row in rows:
            assert row.encrypted_key is not None
            row.encrypted_key = keyring.rotate(row.encrypted_key)
            count += 1
        return count
    except InvalidToken:
        raise AppError("credentials.unreadable", 500) from None
