import logging
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.catalogue import TextTier
from app.ai.estimate import Estimate as Estimate
from app.ai.types import ProviderCredential, Unit
from app.core.errors import AppError

OWN_KEYS = "own_keys"
logger = logging.getLogger(__name__)
type Unavailable = Literal["disabled", "invalid", "over_cap", "unreadable", "no_room"]


@dataclass(frozen=True)
class Slot:
    ref: str
    provider: str
    tier_models: Mapping[TextTier, str]


@dataclass(frozen=True)
class Quote:
    unit: str
    low: str | None
    high: str | None
    ceiling: str | None


@dataclass(frozen=True)
class Amount:
    unit: str
    value: str


@dataclass(frozen=True)
class CallRecord:
    id: UUID
    attempt: int
    provider: str
    model: str
    ref: str
    role: str | None
    status: str
    error_class: str | None
    usage: Mapping[Unit, int | None] | None
    cost_nusd: int | None
    may_have_been_billed: bool
    ceiling_nusd: int | None = None
    over_ceiling: bool = False
    known_cost_nusd: int = 0


@dataclass(frozen=True)
class ActionOutcome:
    status: str
    known_nusd: int
    unknown_cost_calls: int


class Payer(Protocol):
    id: str
    unit: str
    reserves: bool
    replaces_own_keys: bool

    async def available(self, session: AsyncSession, user: UUID) -> bool: ...
    async def slots(self, session: AsyncSession, user: UUID) -> Sequence[Slot]: ...
    async def credential(
        self, user: UUID, slot: Slot, model: str
    ) -> ProviderCredential | Unavailable: ...
    def quote(self, estimate: Estimate) -> Quote: ...
    async def open(
        self, session: AsyncSession, user: UUID, action_id: UUID, estimate: Estimate
    ) -> None: ...
    async def settled(
        self, session: AsyncSession, user: UUID, action_id: UUID, call: CallRecord
    ) -> None: ...
    async def close(
        self, session: AsyncSession, user: UUID, action_id: UUID, outcome: ActionOutcome
    ) -> None: ...
    async def amounts(
        self, session: AsyncSession, user: UUID, action_ids: Sequence[UUID]
    ) -> Mapping[UUID, Amount]: ...


type Payers = Mapping[str, Payer]


async def choose_payer(
    session: AsyncSession, user: UUID, payers: Payers, requested: str | None
) -> Payer:
    if requested is not None:
        payer = payers.get(requested)
        if payer is not None and await payer.available(session, user):
            return payer
    else:
        own = payers.get(OWN_KEYS)
        if own is not None and await own.available(session, user):
            return own
        for payer in payers.values():
            if payer is not own and await payer.available(session, user):
                return payer
    raise AppError("ai.payer_unavailable", 422)


async def payer_amounts(
    session: AsyncSession,
    owner: UUID,
    payers: Payers,
    action_payers: Mapping[UUID, str],
) -> dict[UUID, Amount]:
    grouped = defaultdict[str, list[UUID]](list)
    for action_id, payer_id in action_payers.items():
        if payer_id != OWN_KEYS and payer_id in payers:
            grouped[payer_id].append(action_id)
    result = {}
    for payer_id, action_ids in grouped.items():
        try:
            async with session.begin_nested():
                returned = await payers[payer_id].amounts(session, owner, action_ids)
            result.update(
                {
                    action_id: returned[action_id]
                    for action_id in action_ids
                    if action_id in returned
                }
            )
        except Exception as exc:
            logger.warning("Payer amounts failed (class=%s)", type(exc).__name__)
    return result
