import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import (
    AbstractContextManager,
    aclosing,
    asynccontextmanager,
    nullcontext,
)
from dataclasses import dataclass
from time import monotonic
from typing import cast
from uuid import UUID

from anyio import CancelScope
from cryptography.fernet import MultiFernet
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.catalogue import PLACEHOLDER, Catalogue, Provider, TextTier
from app.ai.errors import (
    RETRYABLE_ERRORS,
    AuthFailed,
    InvalidRequest,
    NotSupported,
    OutcomeUnknown,
    ProviderError,
)
from app.ai.estimate import CallEstimate, Estimate, PairBound, PlannedCall, bound
from app.ai.metering import (
    Attempt,
    DispatchCheck,
    MeteredResult,
    Metering,
    actions,
    calls,
)
from app.ai.own_keys import OwnCredential, OwnKeys, OwnSlot, own_slots
from app.ai.payer import OWN_KEYS, Payer, Slot, Unavailable, choose_payer
from app.ai.types import (
    UNITS,
    CallContext,
    Capability,
    ProviderCredential,
    TextAdapter,
    TextDelta,
    TextRequest,
    TextResult,
    Tier,
)
from app.core.errors import AppError
from app.db.models import Action, Credential, ModelCall
from app.services.credentials import CredentialRepository

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExplicitModel:
    credential_id: UUID
    model: str


type SlotIdentity = UUID | tuple[str, str]


@dataclass(frozen=True)
class Pair:
    slot: Slot
    model: str

    @property
    def provider(self) -> str:
        return self.slot.provider

    @property
    def credential_id(self) -> UUID | None:
        return self.slot.credential_id if isinstance(self.slot, OwnSlot) else None

    @property
    def credential_ref(self) -> str | None:
        return None if isinstance(self.slot, OwnSlot) else self.slot.ref

    @property
    def identity(self) -> SlotIdentity:
        return self.credential_id or (self.provider, self.slot.ref)

    @property
    def supports_cache_marks(self) -> bool:
        return self.provider == "anthropic"


type Reasons = dict[SlotIdentity, Unavailable]


def no_usable_credentials(reasons: Reasons) -> AppError:
    counts = dict.fromkeys(("disabled", "invalid", "over_cap", "unreadable"), 0)
    for reason in reasons.values():
        counts[reason] = counts.get(reason, 0) + 1
    return AppError("ai.no_usable_credentials", 422, dict(counts))


def resolve(
    catalogue: Catalogue,
    rows: list[Credential],
    tier: TextTier,
    role: str | None,
) -> tuple[list[Pair], Reasons]:
    return resolve_slots(catalogue, own_slots(rows), tier, role)


def resolve_slots(
    catalogue: Catalogue, slots: Sequence[Slot], tier: TextTier, role: str | None
) -> tuple[list[Pair], Reasons]:
    pairs = [
        Pair(slot, model) for slot in slots if (model := slot.tier_models.get(tier))
    ]
    candidates = catalogue.candidates(tier, role)
    pairs.extend(
        Pair(slot, candidate.model)
        for candidate in candidates
        if candidate.model != PLACEHOLDER
        for slot in slots
        if slot.provider == candidate.provider
    )
    if not pairs:
        capability, _, name = tier.partition(".")
        raise AppError(
            "ai.no_credential_for_tier",
            422,
            {
                "capability": capability,
                "tier": name,
                "providers": list(dict.fromkeys(item.provider for item in candidates)),
            },
        )
    reasons: Reasons = {}
    seen: set[tuple[SlotIdentity, str]] = set()
    usable: list[Pair] = []
    for pair in pairs:
        key = (pair.identity, pair.model)
        if key in seen:
            continue
        seen.add(key)
        status = pair.slot.status if isinstance(pair.slot, OwnSlot) else "active"
        if status == "disabled" or status == "invalid":
            reasons[pair.identity] = cast(Unavailable, status)
        else:
            usable.append(pair)
    if not usable:
        raise no_usable_credentials(reasons)
    return usable, reasons


class AiRouter:
    def __init__(
        self,
        meter: Metering,
        catalogue: Catalogue,
        keyring: MultiFernet,
        adapters: Mapping[str, TextAdapter],
    ) -> None:
        self.meter = meter
        self.catalogue = catalogue
        self.own_keys = OwnKeys(meter.read, keyring)
        meter.payers = {OWN_KEYS: self.own_keys, **meter.payers}
        self.adapters = adapters

    async def _pairs(
        self,
        ctx: CallContext,
        capability: Capability,
        tier: Tier,
        explicit: ExplicitModel | None,
    ) -> tuple[Payer, list[Pair], Reasons]:
        if not isinstance(ctx, CallContext):
            raise TypeError("A call context is required")
        if capability != Capability.TEXT:
            raise NotSupported().as_app_error()
        async with self.meter.read() as session:
            action = await actions(session, ctx.user).get(ctx.action_id)
            if action.status != "running" or action.project_id != ctx.project_id:
                raise InvalidRequest().as_app_error()
            payer = self.meter.payers.get(action.payer)
            if payer is None:
                raise AppError("ai.payer_unavailable", 422)
            if explicit is not None:
                if payer.id != OWN_KEYS:
                    raise AppError("ai.payer_named_credential", 422)
                row = await CredentialRepository(session, ctx.user).get(
                    explicit.credential_id
                )
                return payer, [Pair(OwnSlot.from_row(row), explicit.model)], {}
            pairs, reasons = await self.candidates(
                session, ctx.user, payer, tier, ctx.role
            )
        return payer, pairs, reasons

    async def candidates(
        self,
        session: AsyncSession,
        user: UUID,
        payer: Payer,
        tier: Tier,
        role: str | None,
    ) -> tuple[list[Pair], Reasons]:
        try:
            slots = await payer.slots(session, user)
        except Exception as exc:
            if payer is self.own_keys:
                raise
            logger.warning("Payer slots failed (class=%s)", type(exc).__name__)
            raise AppError("ai.payer_unavailable", 422) from None
        if payer.id != OWN_KEYS:
            for slot in slots:
                if (
                    isinstance(slot, OwnSlot)
                    or not slot.ref
                    or len(slot.ref) > 64
                    or slot.provider not in self.adapters
                ):
                    raise InvalidRequest().as_app_error()
        return resolve_slots(
            self.catalogue, slots, cast(TextTier, f"text.{tier}"), role
        )

    def pair_bound(self, pair: Pair, plan: PlannedCall) -> PairBound:
        provider = cast(Provider, pair.provider)
        return bound(
            plan,
            provider,
            pair.model,
            self.output_limit(pair),
            self.meter.prices.get(provider, {}).get(pair.model, {}),
            bounded_output=pair.model
            not in self.catalogue.unbounded_output.get(provider, ()),
            supports_schema=self.adapters[provider].supports_json_schema,
        )

    def supports_ceiling(self, pair: Pair) -> bool:
        provider = cast(Provider, pair.provider)
        return pair.model not in self.catalogue.unbounded_output.get(
            provider, ()
        ) and all(
            unit in self.meter.prices.get(provider, {}).get(pair.model, {})
            for unit in UNITS
        )

    async def estimate(
        self,
        session: AsyncSession,
        user: UUID,
        payer_id: str,
        calls: Sequence[PlannedCall],
    ) -> Estimate:
        payer = await choose_payer(session, user, self.meter.payers, payer_id)
        estimates = []
        for plan in calls:
            if plan.capability != Capability.TEXT:
                raise NotSupported().as_app_error()
            if (
                plan.input_bytes < 0
                or plan.messages < 1
                or plan.max_tokens < 1
                or plan.schema_bytes < 0
            ):
                raise InvalidRequest().as_app_error()
            pairs, _ = await self.candidates(session, user, payer, plan.tier, plan.role)
            candidates = {}
            for pair in pairs:
                if self.output_limit(pair) < (plan.needs_output_tokens or 0):
                    continue
                key = (pair.provider, pair.model)
                if key not in candidates:
                    item = self.pair_bound(pair, plan)
                    if not payer.reserves or item.ceiling_nusd is not None:
                        candidates[key] = item
            if not candidates and payer.reserves:
                raise AppError("ai.no_bounded_model", 422)
            ceilings = [
                item.ceiling_nusd
                for item in candidates.values()
                if item.ceiling_nusd is not None
            ]
            ranges = [
                item.expected_nusd
                for item in candidates.values()
                if item.expected_nusd is not None
            ]
            estimates.append(
                CallEstimate(
                    tuple(candidates.values()),
                    max(ceilings)
                    if ceilings and len(ceilings) == len(candidates)
                    else None,
                    (min(low for low, _ in ranges), max(high for _, high in ranges))
                    if ranges
                    else None,
                    plan.input_size,
                )
            )
        return Estimate.of(estimates)

    @asynccontextmanager
    async def open_action(
        self,
        user: UUID,
        kind: str,
        payer_id: str,
        calls: Sequence[PlannedCall],
        *,
        project_id: UUID | None = None,
    ) -> AsyncGenerator[Action, None]:
        async with self.meter.read() as session:
            estimate = await self.estimate(session, user, payer_id, calls)
        async with self.meter.open_action(
            user, kind, project_id, payer=payer_id, estimate=estimate
        ) as action:
            yield action

    async def _prepare(
        self, payer: Payer, owner: UUID, pair: Pair
    ) -> ProviderCredential | Unavailable | None:
        if payer is self.own_keys:
            prepared = await self.own_keys.current_credential(
                owner, pair.slot, pair.model
            )
            if prepared == "unreadable":
                logger.warning("Skipping unreadable credential %s", pair.credential_id)
            return prepared
        try:
            credential = await payer.credential(owner, pair.slot, pair.model)
            if isinstance(credential, str):
                return (
                    "unreadable"
                    if credential
                    not in {"disabled", "invalid", "over_cap", "unreadable", "no_room"}
                    else credential
                )
            if (pair.provider == "openai_compatible") != (
                credential.base_url is not None
            ):
                return "unreadable"
            # The provider adapter alone populates the observation fields.
            return ProviderCredential(
                model=pair.model,
                key=credential.key,
                base_url=credential.base_url,
                preserve_reported_usage=payer.reserves,
            )
        except Exception as exc:
            logger.warning("Payer credential failed (class=%s)", type(exc).__name__)
            return "unreadable"

    async def has_usable_pair(
        self, session: AsyncSession, owner: UUID, tier: Tier, role: str
    ) -> bool:
        return await self.estimate_pair(session, owner, tier, role) is not None

    async def estimate_pair(
        self, session: AsyncSession, owner: UUID, tier: Tier, role: str
    ) -> Pair | None:
        async with aclosing(self.usable_pairs(session, owner, tier, role)) as pairs:
            return await anext(pairs, None)

    async def usable_pairs(
        self, session: AsyncSession, owner: UUID, tier: Tier, role: str
    ) -> AsyncGenerator[Pair, None]:
        # Resolve the same routes without sending a request.
        slots = await self.own_keys.slots(session, owner)
        try:
            pairs, _ = resolve_slots(
                self.catalogue, slots, cast(TextTier, f"text.{tier}"), role
            )
        except AppError as exc:
            if exc.code in {"ai.no_credential_for_tier", "ai.no_usable_credentials"}:
                return
            raise
        checked: dict[UUID, bool] = {}
        for pair in pairs:
            identifier = pair.credential_id
            assert identifier is not None
            if identifier not in checked:
                checked[identifier] = isinstance(
                    await self.own_keys.prepare(session, owner, identifier, pair.model),
                    OwnCredential,
                )
            if checked[identifier]:
                yield pair

    def output_limit(self, pair: Pair) -> int:
        return self.catalogue.output_limit(cast(Provider, pair.provider), pair.model)

    def _candidate_request(
        self, pair: Pair, request: TextRequest
    ) -> TextRequest | None:
        limit = self.output_limit(pair)
        if (
            request.needs_output_tokens is not None
            and request.needs_output_tokens > limit
        ):
            return None
        return (
            request.model_copy(update={"max_tokens": limit})
            if request.max_tokens > limit
            else request
        )

    @staticmethod
    def _failed(errors: list[str], reasons: Reasons) -> AppError:
        if not errors:
            return no_usable_credentials(reasons)
        return AppError("ai.all_credentials_failed", 502, {"errors": errors})

    @staticmethod
    def _error(attempt: Attempt, exc: Exception) -> None:
        if (
            isinstance(exc, OutcomeUnknown)
            and not attempt.credential.preserve_reported_usage
        ):
            attempt.credential.usage = None
        if (
            attempt.credential.request_started is False
            or attempt.credential.refused_before_work
            or (
                isinstance(exc, RETRYABLE_ERRORS)
                and not attempt.credential.response_completed
                and not attempt.credential.response_has_content
            )
        ):
            attempt.may_have_been_billed = False
        attempt.status = "error"
        attempt.error_class = type(exc).__name__
        attempt.invalidate = isinstance(exc, AuthFailed)

    async def generate_text(
        self,
        ctx: CallContext,
        capability: Capability,
        tier: Tier,
        request: TextRequest,
        *,
        explicit: ExplicitModel | None = None,
        can_start: Callable[[], bool] | None = None,
        before_attempt: DispatchCheck | None = None,
        recording: Callable[[], AbstractContextManager[None]] = nullcontext,
        on_result: Callable[[MeteredResult], Awaitable[None]] | None = None,
        plan_index: int | None = None,
    ) -> MeteredResult:
        errors: list[str] = []
        proxy_reached: bool | None = None
        number = 0
        payer, pairs, reasons = await self._pairs(ctx, capability, tier, explicit)
        if payer.reserves:
            # Send the same payload we size, even if the caller edits its request.
            request = request.model_copy(deep=True)
        plan = PlannedCall.of(tier, ctx.role, request) if payer.reserves else None
        no_room: Reasons = {}
        for pair in pairs:
            if pair.credential_id in reasons:
                continue
            limit = self.pair_bound(pair, plan) if plan is not None else None
            if limit is not None and limit.ceiling_nusd is None:
                no_room[pair.identity] = "no_room"
                continue
            prepared = await self._prepare(payer, ctx.user, pair)
            if isinstance(prepared, str):
                reasons[pair.identity] = prepared
                continue
            if prepared is None:
                continue
            reasons.pop(pair.identity, None)
            payload = self._candidate_request(pair, request)
            if payload is None:
                no_room[pair.identity] = "no_room"
                continue
            no_room.pop(pair.identity, None)
            if can_start is not None and not can_start():
                raise InvalidRequest().as_app_error()
            credential = prepared
            number += 1
            attempt = Attempt(
                ctx,
                number,
                pair.credential_id,
                pair.provider,
                credential,
                False,
                monotonic(),
                encrypted_key=credential.encrypted_key
                if isinstance(credential, OwnCredential)
                else None,
                credential_ref=pair.credential_ref,
                bound=limit,
                input_size=plan.input_size if plan is not None else None,
                plan_index=plan_index,
            )
            failure: ProviderError | None = None
            result: TextResult | None = None
            await self.meter.dispatch(attempt, before_attempt, can_start)
            attempt.started = monotonic()
            try:
                adapter = self.adapters[pair.provider]
                if payload.json_schema is not None and not adapter.supports_json_schema:
                    payload = payload.model_copy(update={"json_schema": None})
                attempt.may_have_been_billed = True
                result = await adapter.generate_text(payload, credential)
                credential.usage = result.usage
                credential.request_id = result.provider_request_id
                attempt.status = "ok"
            except ProviderError as exc:
                self._error(attempt, exc)
                failure = exc
            except Exception as exc:
                self._error(attempt, exc)
                raise
            finally:
                if credential.request_started is False:
                    attempt.may_have_been_billed = False
                with CancelScope(shield=True), recording():
                    call_id, cost = await self._record_attempt(attempt)
                    if result is not None and on_result is not None:
                        await on_result(
                            MeteredResult(
                                result,
                                ctx.action_id,
                                call_id,
                                cost,
                                credential.proxy_reached,
                            )
                        )
            if credential.proxy_reached is not None:
                proxy_reached = (proxy_reached is True) or credential.proxy_reached
            if failure is None:
                assert result is not None
                return MeteredResult(
                    result, ctx.action_id, call_id, cost, credential.proxy_reached
                )
            if credential.response_completed or not isinstance(
                failure, RETRYABLE_ERRORS
            ):
                error = failure.as_app_error()
                if proxy_reached is not None:
                    error.params["proxy_reached"] = proxy_reached
                raise error
            errors.append(type(failure).__name__)
        error = self._failed(errors, no_room | reasons)
        if proxy_reached is not None:
            error.params["proxy_reached"] = proxy_reached
        raise error

    async def stream_text(
        self,
        ctx: CallContext,
        capability: Capability,
        tier: Tier,
        request: TextRequest,
        *,
        explicit: ExplicitModel | None = None,
        can_start: Callable[[], bool] | None = None,
        on_record: Callable[[UUID], None] | None = None,
        before_attempt: DispatchCheck | None = None,
        recording: Callable[[], AbstractContextManager[None]] = nullcontext,
        plan_index: int | None = None,
    ) -> AsyncGenerator[TextDelta | MeteredResult, None]:
        errors: list[str] = []
        payer, pairs, reasons = await self._pairs(ctx, capability, tier, explicit)
        if payer.reserves:
            request = request.model_copy(deep=True)
        plan = PlannedCall.of(tier, ctx.role, request) if payer.reserves else None
        no_room: Reasons = {}
        number = 0
        if on_record is not None:
            # Scene versions make successive calls within the same action.
            async with self.meter.read() as session:
                previous = await calls(session, ctx.user).list(
                    limit=1,
                    extra=(ModelCall.action_id == ctx.action_id,),
                    order_by=(ModelCall.attempt.desc(),),
                )
                if previous:
                    number = previous[0].attempt
        for pair in pairs:
            if pair.credential_id in reasons:
                continue
            limit = self.pair_bound(pair, plan) if plan is not None else None
            if limit is not None and limit.ceiling_nusd is None:
                no_room[pair.identity] = "no_room"
                continue
            prepared = await self._prepare(payer, ctx.user, pair)
            if isinstance(prepared, str):
                reasons[pair.identity] = prepared
                continue
            if prepared is None:
                continue
            reasons.pop(pair.identity, None)
            payload = self._candidate_request(pair, request)
            if payload is None:
                no_room[pair.identity] = "no_room"
                continue
            no_room.pop(pair.identity, None)
            if can_start is not None and not can_start():
                raise InvalidRequest().as_app_error()
            credential = prepared
            number += 1
            attempt = Attempt(
                ctx,
                number,
                pair.credential_id,
                pair.provider,
                credential,
                True,
                monotonic(),
                encrypted_key=credential.encrypted_key
                if isinstance(credential, OwnCredential)
                else None,
                credential_ref=pair.credential_ref,
                bound=limit,
                input_size=plan.input_size if plan is not None else None,
                plan_index=plan_index,
            )
            await self.meter.dispatch(attempt, before_attempt, can_start)
            attempt.started = monotonic()
            stream: AsyncGenerator[TextDelta | TextResult, None] | None = None
            sent = False
            failure: ProviderError | None = None
            result: TextResult | None = None
            try:
                attempt.may_have_been_billed = True
                stream = self.adapters[pair.provider].stream_text(payload, credential)
                async for chunk in stream:
                    if isinstance(chunk, TextDelta):
                        sent = True
                        yield chunk
                    else:
                        credential.response_completed = True
                        result = chunk
                if result is None:
                    raise OutcomeUnknown()
                credential.usage = result.usage
                credential.request_id = result.provider_request_id
                attempt.status = "ok"
            except ProviderError as exc:
                self._error(attempt, exc)
                failure = exc
            except Exception as exc:
                self._error(attempt, exc)
                raise
            finally:
                if credential.request_started is False:
                    attempt.may_have_been_billed = False
                with CancelScope(shield=True), recording():
                    try:
                        if stream is not None:
                            await stream.aclose()
                    finally:
                        observation = credential.usage
                        if (
                            (on_record is not None or payer.reserves)
                            and result is None
                            and observation is not None
                            and not credential.response_completed
                            and (
                                not payer.reserves
                                or failure is None
                                or isinstance(failure, OutcomeUnknown)
                            )
                        ):
                            credential.usage = observation.model_copy(
                                update={"token_out": None, "token_reasoning": None}
                            )
                        call_id, cost = await self._record_attempt(attempt, on_record)
            if failure is None and result is not None:
                yield MeteredResult(result, ctx.action_id, call_id, cost)
                return
            assert failure is not None
            if (
                sent
                or credential.response_has_content
                or credential.response_completed
                or not isinstance(failure, RETRYABLE_ERRORS)
            ):
                raise failure.as_app_error()
            errors.append(type(failure).__name__)
        raise self._failed(errors, no_room | reasons)

    async def _record_attempt(
        self, attempt: Attempt, on_record: Callable[[UUID], None] | None = None
    ) -> tuple[UUID, int | None]:
        # asyncio.Task.cancel() can arrive while the metering commit is in flight.
        task = self.meter.track(self.meter.record(attempt))
        try:
            call_id, cost = await asyncio.shield(task)
        except asyncio.CancelledError:
            call_id, _ = await asyncio.shield(task)
            if on_record is not None:
                on_record(call_id)
            raise
        if on_record is not None:
            on_record(call_id)
        return call_id, cost
