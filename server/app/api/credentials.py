from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, cast
from uuid import UUID

from cryptography.fernet import MultiFernet
from fastapi import APIRouter, Query, Request
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.catalogue import PriceMap, Provider, TextTier
from app.ai.router import AiRouter
from app.ai.usage_totals import monthly_credential_totals
from app.core.auth import CurrentUser
from app.core.config import Settings
from app.core.errors import AppError
from app.core.net import validate_outbound_url, validate_outbound_url_offline
from app.core.user_text import UserText, reject_controls
from app.db.base import utc_now
from app.db.models.credentials import Credential
from app.db.session import SessionDependency, WriteSession, write_session
from app.db.types import nusd_to_usd_str, usd_to_nusd
from app.services.credentials import CredentialRepository, decrypt_key

router = APIRouter(prefix="/api/me/credentials")
Label = Annotated[UserText, Field(min_length=1, max_length=120)]
Priority = Annotated[int, Field(strict=True, ge=-(2**31), le=2**31 - 1)]
Money = Annotated[
    UserText, Field(strict=True, max_length=128, pattern=r"^[0-9]+(\.[0-9]+)?$")
]
TIERS: tuple[TextTier, ...] = ("text.fast", "text.strong")


class CredentialFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Label | None = None
    tier_models: dict[str, UserText] | None = None
    priority: Priority | None = None
    monthly_cap_usd: Money | None = None

    @field_validator("tier_models", mode="before")
    @classmethod
    def validate_tiers(cls, value: object) -> object:
        # Reject at the field boundary so arbitrary JSON map keys never enter errors.
        if value is not None and (
            not isinstance(value, dict)
            or not all(
                tier in TIERS and isinstance(model, str)
                for tier, model in value.items()
            )
        ):
            raise ValueError("Expected a map of text tiers to model names")
        return value

    @field_validator("monthly_cap_usd")
    @classmethod
    def validate_cap(cls, value: str | None) -> str | None:
        if value is not None:
            if len(value.partition(".")[2]) > 9:
                raise ValueError("Monthly cap supports at most nine decimal places")
            if usd_to_nusd(Decimal(value)) > 2**63 - 1:
                raise ValueError("Monthly cap exceeds supported range")
        return value

    def storage_values(self) -> dict[str, object]:
        values = self.model_dump(exclude_unset=True, exclude={"key"})
        if "monthly_cap_usd" in self.model_fields_set:
            values.pop("monthly_cap_usd")
            values["monthly_cap_nusd"] = (
                usd_to_nusd(Decimal(self.monthly_cap_usd))
                if self.monthly_cap_usd is not None
                else None
            )
        return values


def strip_pasted_key(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


PastedKey = Annotated[
    SecretStr,
    Field(min_length=1, max_length=16384),
    BeforeValidator(strip_pasted_key),
    BeforeValidator(reject_controls),
]


def encrypt_key(secret: SecretStr, keyring: MultiFernet) -> dict[str, object]:
    key = secret.get_secret_value()
    return {
        "encrypted_key": keyring.encrypt(key.encode("utf-8")),
        "key_last4": key[-4:] if len(key) >= 12 else "",
    }


class CredentialCreate(CredentialFields):
    provider: Provider
    label: Label
    key: PastedKey
    base_url: Annotated[UserText, Field(max_length=2048)] | None = None
    priority: Priority = 0


type CredentialPatchStatus = Literal["active", "disabled"]
type CredentialStatus = Literal["active", "disabled", "invalid"]


class CredentialPatch(CredentialFields):
    status: CredentialPatchStatus | None = None
    key: PastedKey | None = None

    @model_validator(mode="after")
    def forbid_null_updates(self) -> "CredentialPatch":
        for field in self.model_fields_set & {"label", "priority", "status", "key"}:
            if getattr(self, field) is None:
                raise ValueError("Required credential fields cannot be null")
        return self


class CredentialOutput(BaseModel):
    id: UUID
    provider: Provider
    label: str
    base_url: str | None
    masked_key: str
    tier_models: dict[str, str] | None
    priority: int
    monthly_cap_usd: str | None
    status: CredentialStatus
    created_at: datetime
    cap_unreliable: bool = False
    unreadable: bool
    priced: dict[TextTier, bool]

    @classmethod
    def from_row(
        cls,
        row: Credential,
        keyring: MultiFernet,
        prices: PriceMap,
        *,
        cap_unreliable: bool = False,
    ) -> "CredentialOutput":
        return cls(
            cap_unreliable=cap_unreliable,
            unreadable=decrypt_key(row.encrypted_key, keyring) is None,
            priced=priced_tiers(row, prices),
            id=row.id,
            provider=cast(Provider, row.provider),
            label=row.label,
            base_url=row.base_url,
            masked_key="…" + row.key_last4,
            tier_models=row.tier_models,
            priority=row.priority,
            status=cast(CredentialStatus, row.status),
            created_at=row.created_at,
            monthly_cap_usd=(
                nusd_to_usd_str(row.monthly_cap_nusd)
                if row.monthly_cap_nusd is not None
                else None
            ),
        )


def priced_tiers(row: Credential, prices: PriceMap) -> dict[TextTier, bool]:
    provider_prices = prices.get(cast(Provider, row.provider), {})
    models = row.tier_models or {}
    return {
        tier: {"token_in", "token_out"}.issubset(
            provider_prices.get(models.get(tier, ""), {})
        )
        for tier in TIERS
    }


async def unreliable_caps(
    session: AsyncSession, owner: UUID, credentials: list[Credential]
) -> set[UUID]:
    capped = [row.id for row in credentials if row.monthly_cap_nusd is not None]
    totals = await monthly_credential_totals(session, owner, utc_now(), capped)
    return {
        identifier for identifier, total in totals.items() if total.unknown_cost_calls
    }


@router.get("")
async def list_credentials(
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[CredentialOutput]:
    repository = CredentialRepository(session, user.id)
    page = await repository.list(offset=offset, limit=limit)
    unreliable = await unreliable_caps(session, user.id, page)
    keyring: MultiFernet = request.app.state.keyring
    ai: AiRouter = request.app.state.ai
    return [
        CredentialOutput.from_row(
            row, keyring, ai.meter.prices, cap_unreliable=row.id in unreliable
        )
        for row in page
    ]


@router.post("", status_code=201)
async def create_credential(
    data: CredentialCreate,
    request: Request,
    user: CurrentUser,
    session: SessionDependency,
) -> CredentialOutput:
    if (data.provider == "openai_compatible") != (data.base_url is not None):
        raise AppError("credentials.invalid_base_url", 422)
    await session.commit()
    if data.base_url is not None:
        settings: Settings = request.app.state.settings
        if settings.outbound_proxy is not None:
            validate_outbound_url_offline(data.base_url)
        else:
            await validate_outbound_url(
                data.base_url,
                allow_private=settings.allow_private_base_urls,
                dns_timeout=settings.dns_timeout_seconds,
            )
    keyring: MultiFernet = request.app.state.keyring
    values = data.storage_values()
    values.pop("label")
    async with write_session(request) as writer:
        row = await CredentialRepository(writer, user.id).add(
            data.label,
            **values,
            **encrypt_key(data.key, keyring),
        )
    ai: AiRouter = request.app.state.ai
    return CredentialOutput.from_row(row, keyring, ai.meter.prices)


@router.patch("/{identifier}")
async def update_credential(
    identifier: UUID,
    data: CredentialPatch,
    request: Request,
    user: CurrentUser,
    session: WriteSession,
) -> CredentialOutput:
    repository = CredentialRepository(session, user.id)
    values = data.storage_values()
    keyring: MultiFernet = request.app.state.keyring
    if data.key is not None:
        values.update(encrypt_key(data.key, keyring))
    row = await repository.change(identifier, **values)
    ai: AiRouter = request.app.state.ai
    unreliable = await unreliable_caps(session, user.id, [row])
    return CredentialOutput.from_row(
        row, keyring, ai.meter.prices, cap_unreliable=row.id in unreliable
    )


@router.delete("/{identifier}", status_code=204)
async def revoke_credential(
    identifier: UUID,
    user: CurrentUser,
    session: WriteSession,
) -> None:
    await CredentialRepository(session, user.id).revoke(identifier)
