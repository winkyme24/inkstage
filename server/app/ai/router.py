import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import AbstractContextManager, aclosing, nullcontext
from dataclasses import dataclass
from time import monotonic
from typing import Literal, cast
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
from app.ai.metering import (
    Attempt,
    DispatchCheck,
    MeteredResult,
    Metering,
    actions,
    calls,
)
from app.ai.types import (
    CallContext,
    Capability,
    ProviderCredential,
    TextAdapter,
    TextDelta,
    TextRequest,
    TextResult,
    Tier,
)
from app.ai.usage_totals import CostTotals, monthly_credential_totals
from app.core.errors import AppError
from app.db.base import utc_now
from app.db.models import Credential, ModelCall
from app.services.credentials import CredentialRepository, decrypt_key

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExplicitModel:
    credential_id: UUID
    model: str


@dataclass(frozen=True)
class Pair:
    credential_id: UUID
    provider: str
    model: str

    @property
    def supports_cache_marks(self) -> bool:
        return self.provider == "anthropic"


Unavailable = Literal["disabled", "invalid", "over_cap", "unreadable", "no_room"]


def no_usable_credentials(reasons: Mapping[UUID, Unavailable]) -> AppError:
    counts = dict.fromkeys(("disabled", "invalid", "over_cap", "unreadable"), 0)
    for reason in reasons.values():
        counts[reason] = counts.get(reason, 0) + 1
    return AppError("ai.no_usable_credentials", 422, dict(counts))


def resolve(
    catalogue: Catalogue,
    rows: list[Credential],
    tier: TextTier,
    role: str | None,
) -> tuple[list[Pair], dict[UUID, Unavailable]]:
    eligible = sorted(
        (
            row
            for row in rows
            if row.status in {"active", "disabled", "invalid"}
            and row.revoked_at is None
        ),
        key=lambda row: row.priority,
    )
    pairs = [
        Pair(row.id, row.provider, model)
        for row in eligible
        if (model := (row.tier_models or {}).get(tier))
    ]
    candidates = catalogue.candidates(tier, role)
    pairs.extend(
        Pair(row.id, row.provider, candidate.model)
        for candidate in candidates
        if candidate.model != PLACEHOLDER
        for row in eligible
        if row.provider == candidate.provider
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
    statuses = {row.id: row.status for row in eligible}
    reasons: dict[UUID, Unavailable] = {}
    usable: list[Pair] = []
    for pair in dict.fromkeys(pairs):
        status = statuses[pair.credential_id]
        if status == "disabled" or status == "invalid":
            reasons[pair.credential_id] = cast(Unavailable, status)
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
        self.keyring = keyring
        self.adapters = adapters

    async def _pairs(
        self,
        ctx: CallContext,
        capability: Capability,
        tier: Tier,
        explicit: ExplicitModel | None,
    ) -> tuple[list[Pair], dict[UUID, Unavailable]]:
        if not isinstance(ctx, CallContext):
            raise TypeError("A call context is required")
        if capability != Capability.TEXT:
            raise NotSupported().as_app_error()
        async with self.meter.read() as session:
            action = await actions(session, ctx.user).get(ctx.action_id)
            if action.status != "running" or action.project_id != ctx.project_id:
                raise InvalidRequest().as_app_error()
            repository = CredentialRepository(session, ctx.user)
            if explicit is not None:
                row = await repository.get(explicit.credential_id)
                return [Pair(row.id, row.provider, explicit.model)], {}
            rows = await repository.list(limit=None)
        return resolve(self.catalogue, rows, cast(TextTier, f"text.{tier}"), ctx.role)

    async def _prepare(
        self, owner: UUID, pair: Pair
    ) -> tuple[ProviderCredential, bytes] | Unavailable | None:
        async with self.meter.read() as session:
            prepared = await self._prepare_pair(session, owner, pair)
        if prepared == "unreadable":
            logger.warning("Skipping unreadable credential %s", pair.credential_id)
        return prepared

    async def _prepare_pair(
        self, session: AsyncSession, owner: UUID, pair: Pair
    ) -> tuple[ProviderCredential, bytes] | Unavailable | None:
        repository = CredentialRepository(session, owner)
        try:
            row = await repository.get(pair.credential_id)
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
        return (
            ProviderCredential(model=pair.model, key=key, base_url=row.base_url),
            ciphertext,
        )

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
        rows = await CredentialRepository(session, owner).list(limit=None)
        try:
            pairs, _ = resolve(
                self.catalogue, rows, cast(TextTier, f"text.{tier}"), role
            )
        except AppError as exc:
            if exc.code in {"ai.no_credential_for_tier", "ai.no_usable_credentials"}:
                return
            raise
        checked: dict[UUID, bool] = {}
        for pair in pairs:
            if pair.credential_id not in checked:
                checked[pair.credential_id] = isinstance(
                    await self._prepare_pair(session, owner, pair), tuple
                )
            if checked[pair.credential_id]:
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
    def _failed(errors: list[str], reasons: Mapping[UUID, Unavailable]) -> AppError:
        if not errors:
            return no_usable_credentials(reasons)
        return AppError("ai.all_credentials_failed", 502, {"errors": errors})

    @staticmethod
    def _error(attempt: Attempt, exc: Exception) -> None:
        if isinstance(exc, OutcomeUnknown):
            attempt.credential.usage = None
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
    ) -> MeteredResult:
        errors: list[str] = []
        proxy_reached: bool | None = None
        number = 0
        pairs, reasons = await self._pairs(ctx, capability, tier, explicit)
        no_room: dict[UUID, Unavailable] = {}
        for pair in pairs:
            if pair.credential_id in reasons:
                continue
            prepared = await self._prepare(ctx.user, pair)
            if isinstance(prepared, str):
                reasons[pair.credential_id] = prepared
                continue
            if prepared is None:
                continue
            payload = self._candidate_request(pair, request)
            if payload is None:
                no_room[pair.credential_id] = "no_room"
                continue
            no_room.pop(pair.credential_id, None)
            if can_start is not None and not can_start():
                raise InvalidRequest().as_app_error()
            credential, ciphertext = prepared
            number += 1
            attempt = Attempt(
                ctx,
                number,
                pair.credential_id,
                pair.provider,
                credential,
                False,
                monotonic(),
                encrypted_key=ciphertext,
            )
            failure: ProviderError | None = None
            result: TextResult | None = None
            await self.meter.dispatch(attempt, before_attempt, can_start)
            attempt.started = monotonic()
            try:
                adapter = self.adapters[pair.provider]
                if payload.json_schema is not None and not adapter.supports_json_schema:
                    payload = payload.model_copy(update={"json_schema": None})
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
    ) -> AsyncGenerator[TextDelta | MeteredResult, None]:
        errors: list[str] = []
        pairs, reasons = await self._pairs(ctx, capability, tier, explicit)
        no_room: dict[UUID, Unavailable] = {}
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
            prepared = await self._prepare(ctx.user, pair)
            if isinstance(prepared, str):
                reasons[pair.credential_id] = prepared
                continue
            if prepared is None:
                continue
            payload = self._candidate_request(pair, request)
            if payload is None:
                no_room[pair.credential_id] = "no_room"
                continue
            no_room.pop(pair.credential_id, None)
            if can_start is not None and not can_start():
                raise InvalidRequest().as_app_error()
            credential, ciphertext = prepared
            number += 1
            attempt = Attempt(
                ctx,
                number,
                pair.credential_id,
                pair.provider,
                credential,
                True,
                monotonic(),
                encrypted_key=ciphertext,
            )
            await self.meter.dispatch(attempt, before_attempt, can_start)
            attempt.started = monotonic()
            stream: AsyncGenerator[TextDelta | TextResult, None] | None = None
            sent = False
            failure: ProviderError | None = None
            result: TextResult | None = None
            try:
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
                with CancelScope(shield=True), recording():
                    try:
                        if stream is not None:
                            await stream.aclose()
                    finally:
                        observation = credential.usage
                        if (
                            on_record is not None
                            and result is None
                            and observation is not None
                            and not credential.response_completed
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
