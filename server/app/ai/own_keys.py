import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import cast
from uuid import UUID

from cryptography.fernet import MultiFernet
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.catalogue import TextTier
from app.ai.payer import (
    OWN_KEYS,
    ActionOutcome,
    Amount,
    CallRecord,
    Estimate,
    Quote,
    Slot,
    Unavailable,
)
from app.ai.types import ProviderCredential
from app.ai.usage_totals import CostTotals, monthly_credential_totals
from app.core.errors import AppError
from app.db.base import utc_now
from app.db.models import Credential
from app.services.credentials import CredentialRepository, decrypt_key

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OwnSlot(Slot):
    credential_id: UUID
    status: str

    @classmethod
    def from_row(cls, row: Credential) -> "OwnSlot":
        models = cast(Mapping[TextTier, str], row.tier_models or {})
        return cls(str(row.id), row.provider, models, row.id, row.status)


@dataclass
class OwnCredential(ProviderCredential):
    encrypted_key: bytes = field(default=b"", repr=False)


def own_slots(rows: Sequence[Credential]) -> list[OwnSlot]:
    return [
        OwnSlot.from_row(row)
        for row in sorted(rows, key=lambda row: row.priority)
        if row.status in {"active", "disabled", "invalid"} and row.revoked_at is None
    ]


class OwnKeys:
    id = OWN_KEYS
    unit = "usd"
    reserves = False
    replaces_own_keys = False

    def __init__(
        self, read: async_sessionmaker[AsyncSession], keyring: MultiFernet
    ) -> None:
        self.read = read
        self.keyring = keyring

    async def available(self, session: AsyncSession, user: UUID) -> bool:
        return True

    async def slots(self, session: AsyncSession, user: UUID) -> Sequence[OwnSlot]:
        return own_slots(await CredentialRepository(session, user).list(limit=None))

    async def credential(
        self, user: UUID, slot: Slot, model: str
    ) -> OwnCredential | Unavailable:
        return await self.current_credential(user, slot, model) or "unreadable"

    async def current_credential(
        self, user: UUID, slot: Slot, model: str
    ) -> OwnCredential | Unavailable | None:
        assert isinstance(slot, OwnSlot)
        async with self.read() as session:
            prepared = await self.prepare(session, user, slot.credential_id, model)
        if prepared == "unreadable":
            logger.warning("Skipping unreadable credential %s", slot.credential_id)
        return prepared

    async def prepare(
        self, session: AsyncSession, owner: UUID, credential_id: UUID, model: str
    ) -> OwnCredential | Unavailable | None:
        try:
            row = await CredentialRepository(session, owner).get(credential_id)
        except AppError as exc:
            if exc.code == "not_found":
                return None
            raise
        if row.status == "disabled" or row.status == "invalid":
            return cast(Unavailable, row.status)
        cap = row.monthly_cap_nusd
        if cap is not None:
            totals = await monthly_credential_totals(
                session, owner, utc_now(), [row.id]
            )
            if totals.get(row.id, CostTotals()).known_nusd >= cap:
                return "over_cap"
        ciphertext = row.encrypted_key
        key = decrypt_key(ciphertext, self.keyring)
        if ciphertext is None or key is None:
            return "unreadable"
        return OwnCredential(
            model=model, key=key, base_url=row.base_url, encrypted_key=ciphertext
        )

    def quote(self, estimate: Estimate) -> Quote:
        raise NotImplementedError("Payer estimates are not computed yet")

    async def open(
        self, session: AsyncSession, user: UUID, action_id: UUID, estimate: Estimate
    ) -> None:
        pass

    async def settled(
        self, session: AsyncSession, user: UUID, action_id: UUID, call: CallRecord
    ) -> None:
        pass

    async def close(
        self, session: AsyncSession, user: UUID, action_id: UUID, outcome: ActionOutcome
    ) -> None:
        pass

    async def amounts(
        self, session: AsyncSession, user: UUID, action_ids: Sequence[UUID]
    ) -> Mapping[UUID, Amount]:
        return {}
