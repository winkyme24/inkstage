from collections.abc import Mapping, Sequence
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import ForeignKeyConstraint, String, UniqueConstraint, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.ai.metering import create_action, finish_action
from app.ai.payer import ActionOutcome, Amount, CallRecord, Estimate, Payer, Quote, Slot
from app.ai.router import AiRouter
from app.ai.types import ProviderCredential
from app.core.auth import CurrentUser
from app.core.errors import AppError
from app.core.ownership import OwnedMixin, OwnedRepository
from app.db.base import Base, utc_now
from app.db.session import SessionDependency, WriteSession
from app.db.types import nusd_to_usd_str
from app.extensions import Core
from tests.extension_sample import SampleExtension

TABLE = "x_payer_sample_ledger"
LEDGER = "/ledger"
SAMPLE_KEY = "invented-memory-only-key"


class LedgerColumns(OwnedMixin):
    status: Mapped[str] = mapped_column(String(20))
    attempts: Mapped[int]


def map_ledger() -> type[LedgerColumns]:
    class Ledger(LedgerColumns, Base):
        __tablename__ = TABLE
        __table_args__ = (
            UniqueConstraint("id", "owner_id"),
            ForeignKeyConstraint(
                ["id", "owner_id"],
                ["actions.id", "actions.owner_id"],
            ),
        )

    return Ledger


class SamplePayer:
    id = "x.payer_sample.account"
    unit = "sample_unit"
    reserves = False
    replaces_own_keys = False

    def __init__(self, ledger: type[LedgerColumns]) -> None:
        self.ledger = ledger
        self.refuse = False
        self.disabled_for: UUID | None = None
        self.fail = set[str]()
        self.observed = list[CallRecord | ActionOutcome]()

    def rows(self, session: AsyncSession, user: UUID) -> OwnedRepository[LedgerColumns]:
        return OwnedRepository(session, self.ledger, user, true())

    async def available(self, session: AsyncSession, user: UUID) -> bool:
        return user != self.disabled_for

    async def slots(self, session: AsyncSession, user: UUID) -> Sequence[Slot]:
        return [
            Slot(
                "sample-slot",
                "anthropic",
                {"text.fast": "sample", "text.strong": "sample"},
            )
        ]

    async def credential(
        self, user: UUID, slot: Slot, model: str
    ) -> ProviderCredential:
        return ProviderCredential(model=model, key=SAMPLE_KEY)

    def quote(self, estimate: Estimate) -> Quote:
        low, high = estimate.expected_nusd or (None, None)
        return Quote(
            self.unit,
            nusd_to_usd_str(low) if low is not None else None,
            nusd_to_usd_str(high) if high is not None else None,
            nusd_to_usd_str(estimate.ceiling_nusd)
            if estimate.ceiling_nusd is not None
            else None,
        )

    async def open(
        self, session: AsyncSession, user: UUID, action_id: UUID, estimate: Estimate
    ) -> None:
        await self.rows(session, user).create(id=action_id, status="open", attempts=0)
        if self.refuse:
            raise AppError("x.payer_sample.refused", 422)

    async def settled(
        self, session: AsyncSession, user: UUID, action_id: UUID, call: CallRecord
    ) -> None:
        self.observed.append(call)
        rows = self.rows(session, user)
        ledger = await rows.get(action_id)
        assert ledger.status == "open"
        await rows.update(action_id, attempts=ledger.attempts + 1)
        if "settled_db" in self.fail:
            await rows.create(id=action_id, status="open", attempts=0)
        if "settled" in self.fail:
            raise RuntimeError(SAMPLE_KEY)

    async def close(
        self, session: AsyncSession, user: UUID, action_id: UUID, outcome: ActionOutcome
    ) -> None:
        self.observed.append(outcome)
        rows = self.rows(session, user)
        assert (await rows.get(action_id)).status == "open"
        await rows.update(action_id, status=outcome.status)
        if "close" in self.fail:
            raise RuntimeError(SAMPLE_KEY)

    async def amounts(
        self, session: AsyncSession, user: UUID, action_ids: Sequence[UUID]
    ) -> Mapping[UUID, Amount]:
        rows = await self.rows(session, user).list(
            limit=None,
            extra=(self.ledger.id.in_(action_ids),),
        )
        return {row.id: Amount(self.unit, str(row.attempts)) for row in rows}


class PayerSample(SampleExtension):
    name = "payer_sample"

    def __init__(self, ledger: type[LedgerColumns]) -> None:
        self.payer = SamplePayer(ledger)
        self.recovered_at_startup: list[CallRecord | ActionOutcome] = []

    def payers(self) -> Sequence[Payer]:
        return (self.payer,)

    def messages(self) -> Mapping[str, Mapping[str, str]]:
        code = "x.payer_sample.refused"
        return {
            "en": {code: "The sample payer refused."},
            "zh-CN": {code: "示例付费方已拒绝。"},
        }

    def migrations(self) -> Path:
        return Path(__file__).with_name("payer_sample_migrations")

    async def startup(self, core: Core) -> None:
        self.recovered_at_startup = self.payer.observed.copy()

    def routers(self) -> list[APIRouter]:
        router = APIRouter()

        @router.get(LEDGER)
        async def list_rows(
            user: CurrentUser, session: SessionDependency
        ) -> list[dict[str, UUID]]:
            return [
                {"id": row.id} for row in await self.payer.rows(session, user.id).list()
            ]

        @router.get(LEDGER + "/{identifier}")
        async def read_row(
            identifier: UUID, user: CurrentUser, session: SessionDependency
        ) -> dict[str, UUID]:
            return {"id": (await self.payer.rows(session, user.id).get(identifier)).id}

        @router.post(LEDGER, status_code=201)
        async def add_row(
            request: Request, user: CurrentUser, session: WriteSession
        ) -> dict[str, UUID]:
            ai: AiRouter = request.app.state.ai
            action = await create_action(
                session,
                user.id,
                "sample",
                payers=ai.meter.payers,
                requested=self.payer.id,
            )
            await finish_action(
                session,
                user.id,
                action.id,
                "succeeded",
                finished_at=utc_now(),
                payers=ai.meter.payers,
            )
            return {"id": action.id}

        return [router]
