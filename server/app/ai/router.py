from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass
from time import monotonic
from typing import cast
from uuid import UUID

from anyio import CancelScope
from cryptography.fernet import MultiFernet

from app.ai.catalogue import PLACEHOLDER, Catalogue, TextTier
from app.ai.errors import (
    RETRYABLE_ERRORS,
    AuthFailed,
    InvalidRequest,
    NotSupported,
    OutcomeUnknown,
    ProviderError,
)
from app.ai.metering import Attempt, MeteredResult, Metering, actions, monthly_usage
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
from app.core.errors import AppError
from app.db.base import utc_now
from app.db.models import Credential, ModelCall
from app.services.credentials import CredentialRepository, reveal_for_call


@dataclass(frozen=True)
class ExplicitModel:
    credential_id: UUID
    model: str


@dataclass(frozen=True)
class Pair:
    credential_id: UUID
    provider: str
    model: str


def no_usable_credentials() -> AppError:
    return AppError("ai.no_usable_credentials", 422)


def resolve(
    catalogue: Catalogue,
    rows: list[Credential],
    tier: TextTier,
    role: str | None,
) -> list[Pair]:
    eligible = sorted(
        (
            row
            for row in rows
            if row.status in {"active", "disabled"} and row.revoked_at is None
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
    active = {row.id for row in eligible if row.status == "active"}
    usable = list(dict.fromkeys(pair for pair in pairs if pair.credential_id in active))
    if not usable:
        raise no_usable_credentials()
    return usable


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
    ) -> list[Pair]:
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
                if row.status == "invalid":
                    raise AppError("not_found", 404)
                return [Pair(row.id, row.provider, explicit.model)]
            rows = await repository.list(limit=None)
        return resolve(self.catalogue, rows, cast(TextTier, f"text.{tier}"), ctx.role)

    async def _prepare(self, ctx: CallContext, pair: Pair) -> ProviderCredential | None:
        async with self.meter.read() as session:
            repository = CredentialRepository(session, ctx.user)
            try:
                row = await repository.get(pair.credential_id)
                if row.status != "active":
                    return None
                cap = row.monthly_cap_nusd
                if cap is not None:
                    records = await monthly_usage(
                        session, ctx.user, utc_now(), ModelCall.credential_id == row.id
                    )
                    if sum(record.total or 0 for record in records) >= cap:
                        return None
                return ProviderCredential(
                    model=pair.model,
                    key=await reveal_for_call(repository, row.id, self.keyring),
                    base_url=row.base_url,
                )
            except AppError as exc:
                if exc.code == "not_found":
                    return None
                raise

    @staticmethod
    def _failed(errors: list[str]) -> AppError:
        if not errors:
            return no_usable_credentials()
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
    ) -> MeteredResult:
        errors: list[str] = []
        number = 0
        for pair in await self._pairs(ctx, capability, tier, explicit):
            credential = await self._prepare(ctx, pair)
            if credential is None:
                continue
            number += 1
            attempt = Attempt(
                ctx,
                number,
                pair.credential_id,
                pair.provider,
                credential,
                False,
                monotonic(),
            )
            failure: ProviderError | None = None
            try:
                result = await self.adapters[pair.provider].generate_text(
                    request, credential
                )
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
                with CancelScope(shield=True):
                    call_id, cost = await self.meter.record(attempt)
            if failure is None:
                return MeteredResult(result, ctx.action_id, call_id, cost)
            if credential.response_completed or not isinstance(
                failure, RETRYABLE_ERRORS
            ):
                raise failure.as_app_error()
            errors.append(type(failure).__name__)
        raise self._failed(errors)

    async def stream_text(
        self,
        ctx: CallContext,
        capability: Capability,
        tier: Tier,
        request: TextRequest,
        *,
        explicit: ExplicitModel | None = None,
    ) -> AsyncGenerator[TextDelta | MeteredResult, None]:
        errors: list[str] = []
        number = 0
        for pair in await self._pairs(ctx, capability, tier, explicit):
            credential = await self._prepare(ctx, pair)
            if credential is None:
                continue
            number += 1
            attempt = Attempt(
                ctx,
                number,
                pair.credential_id,
                pair.provider,
                credential,
                True,
                monotonic(),
            )
            stream = self.adapters[pair.provider].stream_text(request, credential)
            sent = False
            failure: ProviderError | None = None
            result: TextResult | None = None
            try:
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
                with CancelScope(shield=True):
                    try:
                        await stream.aclose()
                    finally:
                        call_id, cost = await self.meter.record(attempt)
            if failure is None and result is not None:
                yield MeteredResult(result, ctx.action_id, call_id, cost)
                return
            assert failure is not None
            if (
                sent
                or credential.response_completed
                or not isinstance(failure, RETRYABLE_ERRORS)
            ):
                raise failure.as_app_error()
            errors.append(type(failure).__name__)
        raise self._failed(errors)
